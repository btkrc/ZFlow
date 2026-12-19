"""通过旧库结构验证终端聚合、快照和非持久化查看。"""
from decimal import Decimal as D
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.api import create_app
from backend.coinbase import event
from backend.models import MarketStatistics
from backend.storage import Store

P = "XYZ-USD"
T = 1767225600


class TerminalTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Store(Path(tmp.name)/"market.sqlite",P,3)
        self.client = TestClient(create_app(self.db.path))
        self.addCleanup(self.client.close)
        for i in range(3):
            e = event(P,json.dumps(dict(type="heartbeat",product_id=P,last_trade_id=7)))
            self.db.save(P,[(T+i*5,e)],{"buy":[["10.09","2"],["10.01","3"],["9.95","1"]],
                                          "sell":[["10.11","1"],["10.19","1"]]})

    def get(self,route,**kw):
        return self.client.get("/api/v1/"+route,params=dict(product=P,start=T,end=T+60,**kw))

    def test_levels(self):
        r = self.get("terminal",step="0.1",quote=True,large_value=40).json()["data"]["book"]
        self.assertEqual(r["buy"][0],dict(price="10.0",size="50.21",total="50.21",wall=True))
        self.assertEqual(r["buy"][1]["total"],"60.16")
        self.assertEqual(r["sell"][0]["price"],"10.2")
        self.assertEqual(r["sell"][0]["size"],"20.30")
        self.assertEqual(r["spread"],"0.02")
        self.assertEqual(self.get("terminal",step=-1).status_code,422)

    def test_frames(self):
        self.db.gap(P,"测试中断")
        r = self.get("replay",limit=1,offset=1).json()
        self.assertEqual(r["data"][0]["ts"],T+5)
        self.assertEqual(r["integrity"]["frame_count"],3)
        self.assertEqual(r["integrity"]["gaps"]["total"],1)
        self.assertFalse(self.get("replay",offset=3).json()["data"])

    def test_status(self):
        r = self.client.get("/api/v1/system").json()
        self.assertFalse(r["markets"][0]["active"])
        self.assertIsNone(r["markets"][0]["heartbeat"])
        self.assertGreater(r["database"],0)

    def test_view_only(self):
        stats = MarketStatistics("NEW-USD",D(2),D(3),D(1),D("2.25"),D(7))
        with patch("backend.terminal.Coinbase.stats",return_value=stats),patch("backend.terminal.Coinbase.trades",return_value=[]):
            r = self.client.get("/api/v1/public?product=NEW-USD&preview=true").json()
            self.assertEqual(D(r["change"]),D("12.5"))
            self.assertNotIn("NEW-USD",self.db.monitors())

    def test_mixed_events(self):
        events = [event(P,json.dumps(dict(type="l2update",product_id=P,changes=[["buy","10.09","0"]]))),
                  event(P,json.dumps(dict(type="match",product_id=P,trade_id=7,price="10.11",size="3",
                            time="2026-01-01T00:00:13.000000Z",side="sell")))]
        self.db.save(P,[(T+12+i,x) for i,x in enumerate(events)])
        r = self.get("terminal",minimum=35,large_value="30.33000000000001").json()["data"]
        self.assertFalse(r['trades'][0]['large'])
        self.assertEqual(r['book']['bid'],'10.01')
        self.assertEqual(r["changes"][0]["size"],"0")
        self.assertEqual(r["trades"][0]["side"],"buy")
        self.assertEqual(r["flow"]["count"],0)
        self.assertIsNone(r["trades"][0]["maker"])

    def test_recent_tape_independent_of_flow(self):
        with self.db.db() as c:
            c.executemany("INSERT INTO trades VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                ((P,str(i),"2025-12-31T23:00:00.000000Z","sell","buy","2","3",
                  None,None,"rest",1) for i in reversed(range(1,122))))
            c.executemany("INSERT INTO trades VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                ((P,str(i),"2026-01-01T00:00:10.000000Z","buy","sell","1","1",
                  "m","t","ws",0) for i in range(122,1223)))
            c.execute("INSERT INTO trades VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (P,"1223","2026-01-01T00:01:00.000000Z","sell","buy","9","3",None,None,"rest",1))
        r = self.get("terminal",recent=True,tape_side="buy",tape_large=True,large_value=5).json()["data"]
        self.assertEqual(r["tape_ids"],list(map(str,range(121,21,-1))))
        self.assertEqual(len(r["trades"]),100)
        self.assertEqual(r["flow"]["count"],1101)
        self.assertEqual(r["flow"]["cvd"],"-1101")
        self.assertEqual(r["flow"],self.get("flow",large_value=5).json()["data"]["filtered"]["fills"])
        filtered = self.get("terminal",recent=True,minimum=6).json()["data"]
        self.assertEqual(filtered["tape_ids"],r["tape_ids"])
        self.assertEqual(filtered["flow"]["count"],0)
        delta = self.get("terminal",recent=True,minimum=6,known=",".join(r["tape_ids"][1:])).json()["data"]
        self.assertEqual(delta["tape_ids"],r["tape_ids"])
        self.assertEqual([t["id"] for t in delta["trades"]],["121"])
        self.assertEqual(delta["flow"],filtered["flow"])
        self.assertEqual(self.get("terminal",recent=True,minimum=7).json()["data"]["trades"],[])

    def test_runtime(self):
        from backend.runtime import Runtime
        runtime = Runtime()
        self.assertIsNone(self.client.get("/api/v1/system").json()["collector"])
        runtime.report(self.db,True)
        self.assertTrue(self.client.get("/api/v1/system").json()["collector"]["running"])
        runtime.report(self.db,False)
        self.assertFalse(self.client.get("/api/v1/system").json()["collector"]["running"])

    def test_order_evidence(self):
        raw = dict(type="match",product_id=P,trade_id=7,price="10.11",size="3",
                   time="2026-01-01T00:00:13.000000Z",side="sell",maker_order_id="a",taker_order_id="b")
        self.db.save(P,[(T+13,event(P,json.dumps(raw)))])
        self.assertEqual(self.get("orders/a").json()["data"]["raw_events"]["items"][0]["message"],raw)
        self.assertFalse(self.get("orders/c").json()["data"]["raw_events"]["items"])
