"""仅操作独立临时库，覆盖第四阶段跨模块边界。"""
from pathlib import Path
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.api import create_app
from backend.rollup import refresh
from backend.storage import Store
from backend.tests.test_collector import match, msg

P = "XYZ-USD"
T = 1767225600
BOOK = {"buy":[["99","2"]],"sell":[["101","3"]]}


class Integration(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)/"new.sqlite"
        self.s = Store(self.path,P,2)
        self.api = TestClient(create_app(self.path))
        self.addCleanup(self.api.close)

    def get(self,route,**params):
        return self.api.get("/api/v1/"+route,params=dict(product=P,start=T,end=T+120) | params)

    def test_crash_and_restore(self):
        # 模拟子进程在检查点提交后、下一笔事务提交前异常退出。
        code = """
import os,sys
from backend.storage import Store
from backend.tests.test_integration import P,T,BOOK,match
s=Store(sys.argv[1],P,2)
s.save(P,[(T+1,match(1,p=P))],BOOK)
s.reserve(P,'定时',1800,600,8,T+1)
with s.db() as c:
    c.execute("UPDATE monitors SET state='paused'")
    os._exit(37)
"""
        self.assertEqual(subprocess.run([sys.executable,"-c",code,str(self.path)],timeout=12).returncode,37)
        s = Store(self.path,"",2)
        s.recover_start(P)
        self.assertEqual(s.monitors(),{P:"active"})
        self.assertEqual(self.get("simulate",side="buy",amount=1).status_code,404)
        self.assertIsNone(self.get("terminal").json()["data"]["book"])
        with s.db() as db:
            self.assertIn("未知",db.execute("SELECT status FROM samples").fetchone()[0])
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0],"ok")
        s.save(P,[(T+5,msg("snapshot",P,bids=BOOK["buy"],asks=BOOK["sell"]))],BOOK)
        self.assertEqual(self.get("simulate",side="buy",amount=1).json()["data"]["average_price"],"101")
        backup = self.path.with_name("restore.sqlite")
        with s.db() as db:
            out = sqlite3.connect(backup)
            try:
                db.backup(out,pages=256)
                self.assertEqual(out.execute("PRAGMA integrity_check").fetchone()[0],"ok")
                self.assertEqual(out.execute("SELECT start,recovered FROM gaps").fetchone(),(T+1,T+5))
            finally:
                out.close()
        with TestClient(create_app(backup)) as client:
            self.assertEqual(client.get("/api/v1/flow",params=dict(product=P,start=T,end=T+60)).json(),
                             self.get("flow",end=T+60).json())

    def test_late_repair_and_wal_snapshot(self):
        self.s.save(P,[(T+i,match(i,p=P)) for i in (1,3,3)],BOOK)
        with self.s.db() as db:
            self.assertEqual(refresh(db),2)
            db.execute("BEGIN")
            self.assertEqual(db.execute("SELECT count(*) FROM trades").fetchone()[0],2)
            late = match(2,None,None,P).trade
            self.assertEqual(self.s.repair(P,[late,late]),1)
            self.assertEqual(db.execute("SELECT count(*) FROM trades").fetchone()[0],2)
            db.commit()
            self.assertEqual(db.execute("SELECT missing_link FROM trades WHERE id='2'").fetchone()[0],1)
            self.assertEqual(self.get("minutes").json()["data"]["count"],3)
            self.assertEqual(refresh(db),1)
            self.s.save(P,[(T+6,match(2,p=P))])
            self.assertEqual(refresh(db),0)
            self.assertEqual(self.get("minutes").json()["data"]["cvd"],"-2.4E-7")
            self.assertEqual(self.get("flow").json()["data"]["raw"]["fills"]["missing_taker"],0)

    def test_overlay_paging(self):
        for i in (1,8,14,15):
            self.s.save(P,[(T+i,match(i,p=P))],BOOK if i in (1,14) else None)
        older = self.get("replay",limit=1,offset=1).json()
        self.assertEqual(older["data"][0]["until"],T+14)
        self.assertEqual([t["id"] for t in older["overlay"]],["8","1"])
        self.assertEqual([t["id"] for t in self.get("replay",limit=1).json()["overlay"]],["15","14"])

    def test_filtered_scan_truncation(self):
        self.s.save(P,[(T+1,match(1,p=P))],BOOK)
        with self.s.db() as db:
            db.executemany("INSERT INTO trades VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                           ((P,str(i),"2026-01-01T00:00:02Z","buy","sell","2","1",None,None,"rest",1)
                            for i in range(2,1503)))
        data = self.get("replay",minimum=10).json()
        self.assertEqual(data["overlay"],[])
        self.assertTrue(data["limited"])

    def test_legacy_upgrade_repeat_and_rollback(self):
        legacy = self.path.with_name("legacy.sqlite")
        old = sqlite3.connect(legacy)
        try:
            old.executescript("""
                CREATE TABLE monitors(product TEXT PRIMARY KEY,state TEXT);
                INSERT INTO monitors VALUES ('XYZ-USD','paused');
                CREATE TABLE trades(product TEXT,id TEXT,ts TEXT,maker TEXT,taker TEXT,
                  price TEXT,size TEXT,PRIMARY KEY(product,id));
                INSERT INTO trades VALUES ('XYZ-USD','1','2026-01-01T00:00:01Z','buy','sell','1.01','2');
            """)
            backup = self.path.with_name("before.sqlite")
            copy = sqlite3.connect(backup)
            try:
                old.backup(copy)
            finally:
                copy.close()
        finally:
            old.close()
        for _ in range(2):
            migrated = Store(legacy,"NEW-USD",2)
            self.assertEqual(migrated.monitors(),{P:"paused"})
            with migrated.db() as db:
                self.assertEqual(db.execute("SELECT price,size,source,missing_link FROM trades").fetchall(),
                                 [("1.01","2","unknown",1)])
        restored = sqlite3.connect(backup.as_uri()+"?mode=ro",uri=True)
        try:
            self.assertEqual(len(restored.execute("PRAGMA table_info(trades)").fetchall()),7)
            self.assertEqual(restored.execute("SELECT count(*) FROM trades").fetchone()[0],1)
            self.assertEqual(restored.execute("PRAGMA integrity_check").fetchone()[0],"ok")
        finally:
            restored.close()

    def test_corrupt_frame_never_uses_cached_values(self):
        self.s.save(P,[(T+1,match(1,p=P))],BOOK)
        self.assertEqual(self.get("replay").status_code,200)
        with self.s.db() as db:
            db.execute("UPDATE depth SET levels=?",(b"broken",))
        self.assertEqual(self.get("replay").status_code,503)
        self.assertEqual(self.get("simulate",side="buy",amount=1).status_code,503)
        self.assertEqual(self.get("flow").json()["data"]["raw"]["fills"]["count"],1)

    def test_cors_and_admin(self):
        with patch.dict(os.environ,ZFLOW_ORIGINS="https://trusted.invalid,*",ZFLOW_ADMIN_TOKEN="x"*32):
            with TestClient(create_app(self.path)) as client:
                url = "/api/v1/monitors/XYZ-USD/pause"
                for origin,code in [("https://trusted.invalid",200),("https://other.invalid",400)]:
                    r = client.options(url,headers={"Origin":origin,"Access-Control-Request-Method":"POST",
                                                    "Access-Control-Request-Headers":"Authorization"})
                    self.assertEqual(r.status_code,code)
                    self.assertEqual(r.headers.get("access-control-allow-origin"),origin if code==200 else None)
                for action in ("add","pause","resume","remove"):
                    r = client.post("/api/v1/monitors/XYZ-USD/"+action,headers={"Authorization":"Bearer wrong"})
                    self.assertEqual(r.status_code,401)
                self.assertEqual(client.get("/api/v1/system?q="+"a"*2049).status_code,414)
                self.assertNotIn("x"*32,client.get("/api/v1/system").text)
                self.assertEqual(self.s.monitors(),{P:"active"})
