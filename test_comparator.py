import os, sys, tempfile, unittest, types, copy, base64
from pathlib import Path
root = tempfile.TemporaryDirectory()
os.environ.update(COMPARATOR_DATA_DIR=root.name, COMPARATOR_PASSWORD="local-fixture-only", IMMICH_URL="http://fixture.invalid", IMMICH_API_KEY="fixture")
sys.modules["requests"]=types.SimpleNamespace(get=lambda *a,**k: (_ for _ in ()).throw(AssertionError("No real API allowed")))
import app as m
from unittest.mock import patch
def asset(i,w,dt,ck=None):
    return {"id":i,"type":"IMAGE","originalFileName":i+".jpg","fileCreatedAt":dt,"checksum":ck,"exifInfo":{"exifImageWidth":w,"exifImageHeight":w,"fileSizeInByte":w*2,"dateTimeOriginal":dt}}
class ComparatorTests(unittest.TestCase):
    def setUp(self):
        import sqlite3
        with m.connect() as db:
            db.execute("delete from settings"); db.execute("delete from reviews")
        self.a=asset("a",1000,"2020-01-01T00:00:00Z","one")
        self.b=asset("b",2000,"2021-01-01T00:00:00Z","two")
        self.groups=[{"duplicateId":"g","assets":[self.a,self.b]}]
        self.albums=[{"id":"album","albumName":"Protected"}]
        class Response:
            def __init__(self,v): self.v=v
            def json(self): return self.v
        def api(path,**kwargs):
            assert path in ("albums","albums/album","duplicates")
            return Response({"albums":self.albums,"albums/album":{"assets":[self.a],"assetCount":1},"duplicates":self.groups}[path])
        self.p=patch.object(m,"api",api); self.p.start(); self.addCleanup(self.p.stop)
        self.client=m.app.test_client()
        self.headers={"Authorization":"Basic "+base64.b64encode(b"test:local-fixture-only").decode()}
    def get(self,url): return self.client.get(url,headers=self.headers)
    def post(self,url,body): return self.client.post(url,headers=self.headers,json=body)
    def first(self): return self.get("/scan").json["groups"][0]
    def plan(self,g): return {"id":g["id"],"keep":g["keep"],"picks":g["picks"],"revision":g["revision"]}
    def test_auth(self):
        self.assertEqual(self.client.get("/").status_code,401)
        self.assertEqual(self.get("/").status_code,200)
    def test_independent_choice(self):
        g=self.first()
        self.assertEqual(g["keep"],1)
        self.assertEqual(g["picks"]["EXIF date"],0)
        self.assertNotIn("Resolution",g["picks"])
        self.assertEqual(g["category"],"Dates")
    def test_requires_protection_review(self):
        g=self.first(); self.assertEqual(self.post("/review",{"plans":[self.plan(g)]}).status_code,409)
        self.assertEqual(self.post("/settings",{"protected":[]}).status_code,200)
        self.assertEqual(self.post("/review",{"plans":[self.plan(g)]}).status_code,200)
        self.assertEqual(self.get("/scan").json["reviewed"],["g"])
    def test_protected_holds(self):
        g=self.first(); self.post("/settings",{"protected":["album"]})
        self.assertEqual(self.first()["category"],"Protected")
        self.assertEqual(self.post("/review",{"plans":[self.plan(g)]}).status_code,409)
    def test_protected_timeline_complete_and_fail_closed(self):
        class Result:
            def __init__(self,data): self.data=data
            def json(self): return self.data
        self.post("/settings",{"protected":["album"]})
        detail={"assetCount":2,"updatedAt":"fixed","lastModifiedAssetTimestamp":"fixed"}
        counts=[{"count":1,"timeBucket":"bucket1"},{"count":1,"timeBucket":"bucket2"}]
        ids={"bucket1":[self.a["id"]],"bucket2":["other"]}
        def newer_api(path,**kwargs):
            if path=="albums": return Result(self.albums)
            if path=="albums/album": return Result(detail)
            if path=="duplicates": return Result(self.groups)
            if path=="timeline/buckets": return Result(counts)
            if path=="timeline/bucket": return Result({"id":ids[kwargs["params"]["timeBucket"]]})
            raise AssertionError(path)
        with patch.object(m,"api",newer_api):
            self.assertEqual(self.first()["category"],"Protected")
            ids["bucket2"]=[self.a["id"]]
            self.assertEqual(self.get("/scan").status_code,502)
            ids["bucket2"]=[]
            self.assertEqual(self.get("/scan").status_code,502)
            ids["bucket2"]=["other"]
            counts.pop()
            self.assertEqual(self.get("/scan").status_code,502)
    def test_stale_plan(self):
        self.post("/settings",{"protected":[]}); old=self.first(); plan=self.plan(old)
        self.assertEqual(self.post("/review",{"plans":[plan]}).status_code,200)
        self.b["fileCreatedAt"]="2022-01-01T00:00:00Z"
        self.assertNotEqual(self.first()["revision"],old["revision"])
        self.assertEqual(self.get("/scan").json["reviewed"],[])
        self.assertEqual(self.post("/review",{"plans":[plan]}).status_code,409)
    def test_sharpness_rule_migrates_and_can_be_disabled(self):
        m.save("rules",{"resolution":False,"size":True,"earliest":True})
        self.assertTrue(self.get("/scan").json["rules"]["sharpness"])
        self.assertFalse(self.get("/scan").json["rules"]["resolution"])
        self.assertEqual(self.post("/settings",{"rules":{"resolution":False,"size":True,"earliest":True,"sharpness":False}}).status_code,200)
        self.assertFalse(self.get("/scan").json["rules"]["sharpness"])
    def test_ordering_stable(self):
        self.post("/settings",{"protected":[]})
        old=self.first()
        self.assertEqual(self.post("/review",{"plans":[self.plan(old)]}).status_code,200)
        self.groups[0]["assets"].reverse()
        self.assertEqual(self.first()["revision"],old["revision"])
        self.assertEqual(self.get("/scan").json["reviewed"],["g"])
    def test_video_range_read_only(self):
        class Upstream:
            status_code=206
            headers={"Content-Type":"video/mp4","Content-Range":"bytes 1-3/5","Content-Length":"3","Accept-Ranges":"bytes"}
            def iter_content(self,chunk_size): yield b"abc"
            def close(self): pass
        def api(path,**kwargs):
            self.assertEqual(path,"assets/00000000-0000-0000-0000-000000000000/video/playback")
            self.assertEqual(kwargs["headers"]["Range"],"bytes=1-3")
            self.assertTrue(kwargs["stream"])
            return Upstream()
        with patch.object(m,"api",api):
            r=self.client.get("/video/00000000-0000-0000-0000-000000000000",headers={**self.headers,"Range":"bytes=1-3"})
            self.assertEqual(r.status_code,206)
            self.assertEqual(r.headers["Content-Range"],"bytes 1-3/5")
            self.assertEqual(r.data,b"abc")
    def test_exact_vs_visual(self):
        self.assertFalse(self.first()["exact"])
        self.b["checksum"]="one"
        self.assertTrue(self.first()["exact"])
        self.assertEqual(self.first()["category"],"Exact")
    def test_immutable_selection_is_rejected(self):
        self.post("/settings",{"protected":[]}); plan=self.plan(self.first()); plan["picks"]["Resolution"]=0
        self.assertEqual(self.post("/review",{"plans":[plan]}).status_code,400)
if __name__=="__main__": unittest.main(verbosity=2)
