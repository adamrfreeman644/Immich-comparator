import os, json, hmac, sqlite3, hashlib
from datetime import datetime
from contextlib import contextmanager
from flask import Flask, request, jsonify, render_template, Response, abort
import requests
import widget_report

app = Flask(__name__)
BASE = os.environ.get("IMMICH_URL", "").rstrip("/")
KEY = os.environ.get("IMMICH_API_KEY", "")
PASSWORD = os.environ.get("COMPARATOR_PASSWORD", "")
DATA_DIR = os.environ.get("COMPARATOR_DATA_DIR", "/data")
DB = os.path.join(DATA_DIR, "comparator.db")
os.makedirs(DATA_DIR, exist_ok=True)
@contextmanager
def connect():
    db=sqlite3.connect(DB)
    try:
        with db:
            yield db
    finally:
        db.close()

with connect() as db:
    db.execute("create table if not exists settings (key text primary key, value text)")
    db.execute("create table if not exists reviews (id text primary key, plan text, created text)")

@app.before_request
def authenticate():
    a = request.authorization
    if not PASSWORD or not a or not hmac.compare_digest(a.password or "", PASSWORD):
        return Response("Authentication required", 401, {"WWW-Authenticate": 'Basic realm="Immich Comparator"'})
    if request.method == "POST" and not request.is_json:
        abort(415)

def api(path, headers=None, **kwargs):
    if not BASE or not KEY:
        raise RuntimeError("Configure IMMICH_URL and IMMICH_API_KEY")
    r = requests.get(BASE + "/api/" + path, headers={"x-api-key": KEY, **(headers or {})}, timeout=60, **kwargs)
    r.raise_for_status()
    return r

def setting(key, default):
    with connect() as db:
        row = db.execute("select value from settings where key=?", (key,)).fetchone()
    return json.loads(row[0]) if row else default

def save(key, value):
    with connect() as db:
        db.execute("insert or replace into settings values (?,?)", (key,json.dumps(value)))

DEFAULT_RULES={"resolution":True,"size":True,"earliest":True,"sharpness":True}

def configured_rules():
    return {**DEFAULT_RULES,**setting("rules",{})}

SELECTABLE = ("EXIF date", "Asset date", "GPS", "Camera", "Make", "Description", "Favourite", "Rating")

def protected_album_ids(aid):
    detail=api("albums/" + aid).json()
    expected=detail.get("assetCount")
    if type(expected) is not int or expected<0:
        raise RuntimeError("Protected album count unavailable; scan stopped")
    ids=set()
    if isinstance(detail.get("assets"),list):
        assets=detail["assets"]
        ids={a.get("id") for a in assets if isinstance(a,dict) and isinstance(a.get("id"),str)}
        if len(assets)!=expected or len(ids)!=expected:
            raise RuntimeError("Incomplete protected album membership; scan stopped")
    else:
        # Current Immich provides album metadata separately from asset timeline.
        params={"albumId":aid,"withStacked":"false"}
        buckets=api("timeline/buckets",params=params).json()
        if not isinstance(buckets,list):
            raise RuntimeError("Protected album timeline unavailable; scan stopped")
        total=0
        for bucket in buckets:
            if not isinstance(bucket,dict) or type(bucket.get("count")) is not int or not isinstance(bucket.get("timeBucket"),str):
                raise RuntimeError("Invalid protected album timeline; scan stopped")
            result=api("timeline/bucket",params={**params,"timeBucket":bucket["timeBucket"]}).json()
            values=result.get("id") if isinstance(result,dict) else [x.get("id") for x in result if isinstance(x,dict)] if isinstance(result,list) else None
            if not isinstance(values,list) or len(values)!=bucket["count"] or not all(isinstance(v,str) and v for v in values) or len(set(values))!=len(values) or ids.intersection(values):
                raise RuntimeError("Incomplete protected album timeline; scan stopped")
            ids.update(values)
            total+=bucket["count"]
        if total!=expected or len(ids)!=expected:
            raise RuntimeError("Protected album membership count differs; scan stopped")
        check=api("albums/"+aid).json()
        if any(check.get(key)!=detail.get(key) for key in ("assetCount","updatedAt","lastModifiedAssetTimestamp")):
            raise RuntimeError("Protected album changed during scan; refresh to retry")
    return ids

def album_state():
    albums = api("albums").json()
    protected = set(setting("protected", []))
    known = {a["id"] for a in albums}
    if not protected <= known:
        raise RuntimeError("A protected album is inaccessible; scan stopped")
    ids=set()
    for aid in protected:
        ids.update(protected_album_ids(aid))
    return albums, ids

def fields(a):
    e = a.get("exifInfo") or {}
    return {"Filename":a.get("originalFileName"),"Resolution":f'{e.get("exifImageWidth") or 0} x {e.get("exifImageHeight") or 0}',"Bytes":e.get("fileSizeInByte"),"EXIF date":e.get("dateTimeOriginal"),"Asset date":a.get("fileCreatedAt"),"GPS":[e.get("latitude"),e.get("longitude")] if e.get("latitude") is not None and e.get("longitude") is not None else None,"Camera":e.get("model"),"Make":e.get("make"),"Description":e.get("description"),"Favourite":a.get("isFavorite"),"Rating":e.get("rating"),"Duration":a.get("duration")}

def pixels(a):
    e=a.get("exifInfo") or {}
    return (e.get("exifImageWidth") or 0)*(e.get("exifImageHeight") or 0)

def credible(v):
    try:
        d=datetime.fromisoformat(v.replace("Z","+00:00"))
        return 1980 <= d.year <= datetime.now().year
    except (ValueError,AttributeError,TypeError):
        return False

def classify(g, protected):
    assets=sorted(g["assets"],key=lambda a:a["id"])
    if len(assets)<2: return None
    rows=[fields(a) for a in assets]
    rules=configured_rules()
    keep=max(range(len(assets)),key=lambda i:(pixels(assets[i]) if rules.get("resolution") else 0,(rows[i]["Bytes"] or 0) if rules.get("size") else 0))
    exact=bool(assets[0].get("checksum")) and all(a.get("checksum")==assets[0]["checksum"] for a in assets)
    different=[k for k in rows[0] if any(r[k]!=rows[0][k] for r in rows)]
    if any(a["id"] in protected for a in assets): category="Protected"
    elif any(a.get("type")=="VIDEO" for a in assets): category="Videos"
    elif exact: category="Exact"
    elif "EXIF date" in different or "Asset date" in different: category="Dates"
    elif any(k in different for k in ("GPS","Camera","Make","Description","Favourite","Rating")): category="Metadata"
    elif "Resolution" in different: category="Resolution"
    else: category="Visual review"
    picks={}
    for k in SELECTABLE:
        candidates=[i for i,r in enumerate(rows) if r[k] is not None and r[k]!=""]
        if k in ("EXIF date","Asset date") and rules.get("earliest"):
            valid=[i for i in candidates if credible(rows[i][k])]
            picks[k]=min(valid,key=lambda i:datetime.fromisoformat(rows[i][k].replace("Z","+00:00")).timestamp()) if valid else keep
        elif k=="Favourite": picks[k]=next((i for i in candidates if rows[i][k]),keep)
        else: picks[k]=keep if keep in candidates else (candidates[0] if candidates else keep)
    revision = hashlib.sha256(json.dumps({"assets":[{"id":a["id"],"type":a.get("type"),"checksum":a.get("checksum")} for a in assets],"rows":rows,"exact":exact},sort_keys=True,default=str).encode()).hexdigest()
    return {"revision":revision,"id":g["duplicateId"],"assets":[{"id":a["id"],"type":a.get("type")} for a in assets],"rows":rows,"keep":keep,"picks":picks,"category":category,"exact":exact,"different":different}

def widget_snapshot(groups=None, reviewed=None, generation=None):
    if not os.environ.get("COMPARATOR_WIDGET_REPORT_DIR"):
        return
    try:
        with connect() as db:
            count=db.execute("select count(*) from reviews").fetchone()[0]
        confirmed=setting("protection_confirmed",False)
        if groups is None:
            generation=widget_report.invalidate_generation()
            report=widget_report.invalidated(count,confirmed)
        else:
            report=widget_report.summarize(groups,reviewed,confirmed,count)
        widget_report.publish(report,generation)
    except Exception:
        app.logger.warning("Optional widget summary unavailable")

@app.errorhandler(Exception)
def error(e):
    if request.endpoint in ("scan", "settings", "review"):
        widget_snapshot()
    return jsonify(error=str(e)), getattr(e,"code",502)

@app.get("/")
def home(): return render_template("index.html")

@app.get("/scan")
def scan():
    generation=widget_report.begin_scan()
    albums, protected=album_state()
    groups=api("duplicates").json()
    with connect() as db:
        reviewed={r[0]:json.loads(r[1]) for r in db.execute("select id,plan from reviews")}
    result=[g for g in (classify(g,protected) for g in groups) if g]
    valid=[g["id"] for g in result if g["category"]!="Protected" and reviewed.get(g["id"],{}).get("snapshot",{}).get("revision")==g["revision"]]
    widget_snapshot(result,valid,generation)
    return jsonify(groups=result,albums=[{"id":a["id"],"name":a.get("albumName")} for a in albums],protected=setting("protected",[]),protection_confirmed=setting("protection_confirmed",False),rules=configured_rules(),reviewed=valid)

@app.post("/settings")
def settings():
    body=request.get_json()
    if "protected" in body:
        known={a["id"] for a in api("albums").json()}
        if not set(body["protected"])<=known: abort(400)
        save("protected",body["protected"])
        save("protection_confirmed",True)
    if "rules" in body: save("rules",{k:bool(body["rules"].get(k)) for k in DEFAULT_RULES})
    widget_snapshot()
    return jsonify(ok=True)

@app.get("/preview/<uuid:aid>")
def preview(aid):
    r=api(f"assets/{aid}/thumbnail",params={"size":"preview"})
    return Response(r.content,content_type=r.headers.get("Content-Type","image/jpeg"),headers={"Cache-Control":"private, max-age=300"})

@app.get("/video/<uuid:aid>")
def video(aid):
    # Stream Immich's playback representation, preserving byte ranges for seeking.
    headers={"Accept-Encoding":"identity"}
    if request.headers.get("Range"):
        headers["Range"]=request.headers["Range"]
    upstream=api(f"assets/{aid}/video/playback",headers=headers,stream=True)
    response_headers={"Cache-Control":"private, no-store"}
    for name in ("Content-Type","Content-Length","Content-Range","Accept-Ranges"):
        if name in upstream.headers:
            response_headers[name]=upstream.headers[name]
    def chunks():
        try:
            yield from upstream.iter_content(chunk_size=256*1024)
        finally:
            upstream.close()
    response=Response(chunks(),status=upstream.status_code,headers=response_headers)
    response.call_on_close(upstream.close)
    return response

@app.post("/review")
def review():
    body=request.get_json()
    if not setting("protection_confirmed",False): return jsonify(error="Confirm protected albums before saving plans"),409
    _, protected=album_state()
    groups={g["duplicateId"]:g for g in api("duplicates").json()}
    plans=body["plans"]
    validated=[]
    for plan in plans:
        g=groups.get(plan["id"])
        if not g: abort(409)
        current=classify(g,protected)
        if not current or current["category"]=="Protected" or plan.get("revision")!=current["revision"]: return jsonify(error="Group changed or protected; refresh and review it again"),409
        n=len(current["assets"])
        if not isinstance(plan["keep"],int) or not 0<=plan["keep"]<n: abort(400)
        if set(plan.get("picks",{})) != set(SELECTABLE) or any(not isinstance(i,int) or not 0<=i<n for i in plan["picks"].values()): abort(400)
        validated.append((plan["id"],json.dumps({"plan":plan,"snapshot":current}),datetime.now().isoformat()))
    with connect() as db:
        db.executemany("insert or replace into reviews values (?,?,?)",validated)
    widget_snapshot()
    return jsonify(saved=len(validated),mode="plan only")

@app.get("/history")
def history():
    with connect() as db:
        return jsonify([{"id":i,"plan":json.loads(p),"created":d} for i,p,d in db.execute("select * from reviews order by created desc")])

