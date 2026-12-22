import os, json, hmac, sqlite3
from datetime import datetime
from flask import Flask, request, jsonify, render_template, Response, abort
import requests

app = Flask(__name__)
BASE = os.environ.get("IMMICH_URL", "").rstrip("/")
KEY = os.environ.get("IMMICH_API_KEY", "")
PASSWORD = os.environ.get("COMPARATOR_PASSWORD", "")
DB = "/data/comparator.db"
os.makedirs("/data", exist_ok=True)
with sqlite3.connect(DB) as db:
    db.execute("create table if not exists settings (key text primary key, value text)")
    db.execute("create table if not exists reviews (id text primary key, plan text, created text)")

@app.before_request
def authenticate():
    a = request.authorization
    if not PASSWORD or not a or not hmac.compare_digest(a.password or "", PASSWORD):
        return Response("Authentication required", 401, {"WWW-Authenticate": 'Basic realm="Immich Comparator"'})
    if request.method == "POST" and not request.is_json:
        abort(415)

def api(path, **kwargs):
    if not BASE or not KEY:
        raise RuntimeError("Configure IMMICH_URL and IMMICH_API_KEY")
    r = requests.get(BASE + "/api/" + path, headers={"x-api-key": KEY}, timeout=60, **kwargs)
    r.raise_for_status()
    return r

def setting(key, default):
    with sqlite3.connect(DB) as db:
        row = db.execute("select value from settings where key=?", (key,)).fetchone()
    return json.loads(row[0]) if row else default

def save(key, value):
    with sqlite3.connect(DB) as db:
        db.execute("insert or replace into settings values (?,?)", (key,json.dumps(value)))

def album_state():
    albums = api("albums").json()
    protected = set(setting("protected", []))
    known = {a["id"] for a in albums}
    if not protected <= known:
        raise RuntimeError("A protected album is inaccessible; scan stopped")
    ids = set()
    for aid in protected:
        detail = api("albums/" + aid).json()
        assets = detail["assets"]
        if detail.get("assetCount", len(assets)) != len(assets):
            raise RuntimeError("Incomplete protected album membership")
        ids.update(a["id"] for a in assets)
    return albums, ids

def fields(a):
    e = a.get("exifInfo") or {}
    return {"Filename":a.get("originalFileName"),"Resolution":f'{e.get("exifImageWidth") or 0} × {e.get("exifImageHeight") or 0}',"Bytes":e.get("fileSizeInByte"),"EXIF date":e.get("dateTimeOriginal"),"Asset date":a.get("fileCreatedAt"),"GPS":[e.get("latitude"),e.get("longitude")] if e.get("latitude") is not None and e.get("longitude") is not None else None,"Camera":e.get("model"),"Make":e.get("make"),"Description":e.get("description"),"Favourite":a.get("isFavorite"),"Rating":e.get("rating"),"Duration":a.get("duration")}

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
    assets=g["assets"]
    if len(assets)<2: return None
    rows=[fields(a) for a in assets]
    rules=setting("rules",{"resolution":True,"size":True,"earliest":True})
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
    for k in rows[0]:
        candidates=[i for i,r in enumerate(rows) if r[k] is not None and r[k]!=""]
        if k in ("EXIF date","Asset date") and rules.get("earliest"):
            valid=[i for i in candidates if credible(rows[i][k])]
            picks[k]=min(valid,key=lambda i:datetime.fromisoformat(rows[i][k].replace("Z","+00:00")).timestamp()) if valid else keep
        elif k=="Favourite": picks[k]=next((i for i in candidates if rows[i][k]),keep)
        else: picks[k]=keep if keep in candidates else (candidates[0] if candidates else keep)
    return {"id":g["duplicateId"],"assets":[{"id":a["id"],"type":a.get("type")} for a in assets],"rows":rows,"keep":keep,"picks":picks,"category":category,"exact":exact,"different":different}

@app.errorhandler(Exception)
def error(e):
    return jsonify(error=str(e)), getattr(e,"code",502)

@app.get("/")
def home(): return render_template("index.html")

@app.get("/scan")
def scan():
    albums, protected=album_state()
    groups=api("duplicates").json()
    with sqlite3.connect(DB) as db:
        reviewed={r[0] for r in db.execute("select id from reviews")}
    result=[classify(g,protected) for g in groups]
    return jsonify(groups=[g for g in result if g],albums=[{"id":a["id"],"name":a.get("albumName")} for a in albums],protected=setting("protected",[]),rules=setting("rules",{"resolution":True,"size":True,"earliest":True}),reviewed=list(reviewed))

@app.post("/settings")
def settings():
    body=request.get_json()
    if "protected" in body:
        known={a["id"] for a in api("albums").json()}
        if not set(body["protected"])<=known: abort(400)
        save("protected",body["protected"])
    if "rules" in body: save("rules",{k:bool(body["rules"].get(k)) for k in ("resolution","size","earliest")})
    return jsonify(ok=True)

@app.get("/preview/<uuid:aid>")
def preview(aid):
    r=api(f"assets/{aid}/thumbnail",params={"size":"preview"})
    return Response(r.content,content_type=r.headers.get("Content-Type","image/jpeg"),headers={"Cache-Control":"private, max-age=300"})

@app.post("/review")
def review():
    body=request.get_json()
    _, protected=album_state()
    groups={g["duplicateId"]:g for g in api("duplicates").json()}
    plans=body["plans"]
    validated=[]
    for plan in plans:
        g=groups.get(plan["id"])
        if not g: abort(409)
        current=classify(g,protected)
        if not current or current["category"]=="Protected": abort(409)
        n=len(current["assets"])
        if not isinstance(plan["keep"],int) or not 0<=plan["keep"]<n: abort(400)
        if any(k not in current["rows"][0] or not isinstance(i,int) or not 0<=i<n for k,i in plan["picks"].items()): abort(400)
        validated.append((plan["id"],json.dumps({"plan":plan,"snapshot":current}),datetime.now().isoformat()))
    with sqlite3.connect(DB) as db:
        db.executemany("insert or replace into reviews values (?,?,?)",validated)
    return jsonify(saved=len(validated),mode="plan only")

@app.get("/history")
def history():
    with sqlite3.connect(DB) as db:
        return jsonify([{"id":i,"plan":json.loads(p),"created":d} for i,p,d in db.execute("select * from reviews order by created desc")])
