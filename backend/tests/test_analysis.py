"""第二阶段数值、证据、空窗、隔离和 API 资源约束回归。"""
from decimal import Decimal as D
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient

from backend.analytics import Threshold,flow,liquidity,simulate,sorted_book
from backend.api import create_app
from backend.coinbase import event
from backend.patterns import patterns
from backend.storage import Store,pack

P = "AAA-USD"
T = 1767225600


def fill(i,size,side="buy",maker="m",taker="t",price="10"):
    return dict(ts=T+i,id=str(i),price=D(price),size=D(size),value=D(size)*D(price),
                maker_id=maker,taker_id=taker,side=side)


def snapshot(delta=0):
    return [["b1","buy",str(99+delta),"100"],["a1","sell",str(101+delta),"100"],
            ["b2","buy",str(98+delta),"200"],["a2","sell",str(102+delta),"200"]]


class Calculations(unittest.TestCase):
    def test_flow(self):
        rows = [fill(1,"0.1"),fill(2,"0.2"),fill(65,"0.05","sell",None,None)]
        r = flow(rows,Threshold(notional=D("2.5")),D("1.2"),D(120),60)
        raw = r["raw"]
        self.assertEqual(raw["fills"]["net_quote"],D("2.5"))
        self.assertEqual(raw["fills"]["cvd"],D("0.25"))
        self.assertEqual(raw["series"][0]["cvd"],D("0.3"))
        self.assertEqual(raw["fills"]["buy"]["large_count"],0)
        self.assertEqual(raw["active_orders"]["buy"]["large_count"],1)
        self.assertEqual(raw["fills"]["missing_taker"],1)
        self.assertEqual(r["filtered"]["fills"]["count"],1)
        self.assertEqual(len(rows),3)

    def test_depth(self):
        b = sorted_book({"buy":[["99","5"],["99.9","2"]],"sell":[["100.1","3"]]})
        r = liquidity(b,Threshold(fraction=D(".5")))
        self.assertEqual(r["mid"],100)
        self.assertEqual(r["imbalance"],D(".4"))
        self.assertEqual(r["buy"]["bands"]["0.001"],2)
        self.assertEqual(r["buy"]["bands"]["0.01"],7)
        self.assertEqual(r["buy"]["walls"][0]["size"],5)

    def test_simulation(self):
        b = sorted_book({"buy":[["9","10"]],"sell":[["11","2"],["12","3"]]})
        r = simulate(b,"buy",D(4),"base")
        self.assertEqual(r["average_price"],D("11.5"))
        self.assertEqual(r["levels_used"],2)
        self.assertEqual(simulate(b,"sell",D(45),"quote")["filled_base"],5)
        r = simulate(b,"buy",D(60),"quote")
        self.assertFalse(r["sufficient"])
        self.assertEqual(r["remaining"],2)
        self.assertEqual(b["sell"][0][1],2)

    def test_empty_side(self):
        b = sorted_book({"buy":[],"sell":[]})
        self.assertIsNone(liquidity(b,Threshold())["mid"])
        self.assertIsNone(simulate(b,"buy",D(1),"base")["average_price"])

    def test_structure(self):
        result = patterns([(T,1,snapshot()),(T+60,2,snapshot(1))],[],Threshold(),[])
        s = result["structures"][-1]
        self.assertEqual(s["center"],101)
        self.assertEqual(s["layers"][1]["distance_ratio"],2)
        self.assertEqual(s["layers"][1]["bid_quantity_ratio"],2)
        self.assertEqual(s["observed_span"],60)
        self.assertEqual(s["movement"],"上移")
        self.assertEqual(s["evidence"],"算法推断")

    def test_partial_and_refill(self):
        nxt = snapshot()
        nxt[0][-1] = "30"
        nxt.append(["fresh","buy","99","100"])
        r = patterns([(T,1,snapshot()),(T+60,2,nxt)],
                     [fill(5,70,"sell","b1",price="99")],Threshold(quantity=D(90)),[])
        order = next(x for x in r["orders"] if x["id"]=="b1")
        self.assertEqual(order["last_size"],30)
        self.assertEqual(order["observed_fill"],70)
        self.assertIsNone(order["cancelled"])
        self.assertEqual(r["candidates"][0]["type"],"疑似补单")
        self.assertEqual(r["candidate_summary"]["buy"]["replenishments"],1)

    def test_migration_and_gap(self):
        nxt = snapshot()
        nxt[0] = ["other","buy","97","102"]
        samples = [(T,1,snapshot()),(T+60,2,nxt)]
        r = patterns(samples,[],Threshold(quantity=90),[])
        self.assertEqual(r["disappearances"][0]["reason"],"未知")
        self.assertEqual(r["candidate_summary"]["buy"]["migrations"],1)
        self.assertTrue(all(x["evidence"]=="算法推断" for x in r["candidates"]))
        blocked = patterns(samples,[],Threshold(quantity=90),[(T+10,T+30)])
        self.assertFalse(blocked["candidates"])
        self.assertIsNone(blocked["candidate_summary"])

    def test_known_fill_not_cancelled(self):
        r = patterns([(T,1,snapshot()),(T+60,2,snapshot()[1:])],
                     [fill(2,100,"sell","b1",price="99")],Threshold(quantity=90),[])
        self.assertFalse(r["candidates"])
        self.assertEqual(r["orders"][0]["terminal"],"未知")


class API(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.s = Store(Path(tmp.name)/"market.sqlite",P,3)
        self.client = TestClient(create_app(self.s.path))
        self.addCleanup(self.client.close)
        rows = []
        for i in (1,2,3):
            e = event(P,json.dumps(dict(type="match",trade_id=i,product_id=P,
                time=f"2026-01-01T00:00:0{i}.000000Z",side="sell",price="0.123456",
                size="10.01",maker_order_id="m",taker_order_id="t")))
            rows.append((T+i,e))
        self.s.save(P,rows,{"buy":[["99","1"]],"sell":[["101","2"]]})
        with self.s.db() as c:
            c.execute("""INSERT INTO samples(product,started,venue_time,sequence,data)
                VALUES (?,?,?,?,?)""",(P,T+1,"2026-01-01T00:00:01.000000000Z",1,pack(snapshot())))

    def get(self,route,**kw):
        args = dict(start=T,end=T+120,product=P)
        args.update(kw)
        return self.client.get("/api/v1/"+route,params=args)

    def test_research_revision(self):
        initial = self.get("research",revision="init").json()
        rev = initial["revision"]
        with patch("backend.queries.patterns",side_effect=AssertionError("未变化时不应执行分析")):
            same = self.get("research",revision=rev,end=T+130).json()
            self.assertEqual(same,{"unchanged":True})
        expired = self.get("research",revision=rev,start=T+2).json()
        self.assertEqual(expired["data"]["samples"],0)
        self.assertNotEqual(expired["revision"],rev)
        with self.s.db() as db:
            db.execute("""INSERT INTO samples(product,started,venue_time,sequence,data)
                VALUES (?,?,?,?,?)""",(P,T+30,"2026-01-01T00:00:30.000000Z",2,pack(snapshot())))
        changed = self.get("research",revision=rev).json()
        self.assertEqual(changed["data"]["samples"],2)
        self.assertEqual(changed["data"]["comparable_intervals"],1)
        with self.s.db() as db:
            db.execute("INSERT INTO gaps(product,start,reason,recovered) VALUES (?,?,?,?)",(P,T+8,"测试",T+12))
        gap = self.get("research",revision=changed["revision"]).json()
        self.assertEqual(gap["data"]["comparable_intervals"],0)
        tracked = self.get("research",revision=gap["revision"],large_size=10).json()
        with self.s.db() as db:
            db.execute("UPDATE trades SET maker_id='b1' WHERE product=? AND id='3'",(P,))
        fill = self.get("research",revision=tracked["revision"],large_size=10).json()
        self.assertNotEqual(fill["revision"],tracked["revision"])
        self.assertEqual(fill["data"]["orders"]["items"][0]["observed_fill"],"10.01")
        self.assertNotIn("revision",self.get("research").json())

    def test_agent(self):
        a = self.get("agent/market",large_size=90,minimum=2).json()
        self.assertEqual(a["data"]["flow"]["raw"]["fills"]["cvd"],"30.03")
        self.assertEqual(a["data"]["flow"]["filtered"]["fills"]["count"],0)
        self.assertEqual(a["data"]["research"]["orders"]["total"],4)
        self.assertIsNone(a["data"]["research"]["candidate_summary"])
        self.assertEqual(a["data"]["liquidity"]["mid"],"100")
        self.assertEqual(self.s.stats(P,100)["逐笔"]["组数"],3)

    def test_isolation_and_limits(self):
        self.assertEqual(self.get("book",product="BBB-USD").status_code,404)
        self.assertEqual(self.get("trades",limit=1,offset=1).json()["data"]["items"][0]["id"],"2")
        self.assertEqual(self.get("flow",end=T+3).json()["data"]["raw"]["fills"]["count"],2)
        for query in (dict(limit=101),dict(end=T),dict(end=T+2592001),
                      dict(exchange="fake"),dict(minimum=-1),dict(product="../")):
            self.assertEqual(self.get("flow",**query).status_code,422)
        self.assertEqual(self.get("simulate",side="buy",amount=0).status_code,422)

    def test_routes(self):
        for route in ("health","monitors","products","exchanges","book","liquidity","liquidity/history",
                      "snapshots","heatmap","research","integrity"):
            self.assertEqual(self.get(route).status_code,200,route)
        self.assertEqual(self.get("simulate",side="buy",amount=2).json()["data"]["filled_quote"],"202")
        self.assertIn("/api/v1/agent/market",self.client.get("/openapi.json").json()["paths"])

    def test_management(self):
        url = f"/api/v1/monitors/{P}/pause"
        with patch.dict(os.environ,{"ZFLOW_ADMIN_TOKEN":""}):
            self.assertEqual(self.client.post(url).status_code,403)
        with patch.dict(os.environ,{"ZFLOW_ADMIN_TOKEN":"x"*32}):
            self.assertEqual(self.client.post(url).status_code,401)
            r = self.client.post(url,headers={"Authorization":"Bearer "+"x"*32})
            self.assertEqual(r.json()[P],"paused")

    def test_incremental_minutes(self):
        from backend.rollup import refresh
        with self.s.db() as c:
            self.assertEqual(refresh(c),3)
            self.assertEqual(refresh(c),0)
        self.assertEqual(self.get("minutes").json()["data"]["count"],3)
        new = event(P,json.dumps(dict(type="match",trade_id=4,product_id=P,
            time="2026-01-01T00:00:04.000000Z",side="buy",price="0.123456",size="1.01")))
        self.s.save(P,[(T+4,new)])
        exact = self.get("flow").json()["data"]["raw"]["fills"]
        for i in range(2):
            data = self.get("minutes").json()["data"]
            for k in ("cvd","net_quote","count"):
                self.assertEqual(data[k],exact[k])
            with self.s.db() as c:
                refresh(c)
        self.assertEqual(self.get("minutes",start=T+1.5).json()["data"]["count"],3)
        self.assertEqual(self.get("minutes",minimum="10").status_code,422)

    def test_book_replay(self):
        update = event(P,json.dumps(dict(type="l2update",product_id=P,
                        changes=[["buy","99","0"],["buy","98","1.25"]])))
        self.s.save(P,[(T+4,update)])
        self.assertEqual(self.get("book").json()["data"]["levels"]["buy"],[["98","1.25"]])
        self.assertEqual(self.get("book",end=T+4).json()["data"]["levels"]["buy"],[["99","1"]])

    def test_all_periods(self):
        for period in ("1m","5m","15m","1h","4h","24h","7d","30d"):
            result = self.client.get("/api/v1/flow",params=dict(product=P,period=period,end=T+50))
            self.assertEqual(result.json()["data"]["raw"]["fills"]["count"],3)

    def test_request_limit(self):
        for _ in range(120):
            r = self.client.get("/api/v1/health")
            self.assertEqual(r.status_code,200)
        self.assertEqual(self.client.get("/api/v1/health").status_code,429)

    def test_independent_thresholds(self):
        r = self.get("agent/market",large_value=12000).json()
        self.assertEqual(r["thresholds"],dict(quantity=None,notional="12000",fraction=None))
        self.assertEqual(r["data"]["research"]["orders"]["total"],2)
        r = self.get("research",large_size=300,large_value=15000,depth_fraction="0.9").json()
        self.assertEqual(r["data"]["orders"]["total"],2)
        self.assertEqual(self.get("research",large_size=300).json()["data"]["orders"]["total"],0)

    def test_order_detail(self):
        row = self.get("orders/m").json()["data"]
        self.assertEqual(row["maker_id"]["trades"]["total"],3)
        self.assertEqual(row["maker_id"]["observed_size"],"30.03")
        self.assertEqual(row["terminal"],"未知")
        self.assertFalse(row["observations"]["items"][0]["visible"])
        self.assertTrue(self.get("orders/b1").json()["data"]["observations"]["items"][0]["visible"])

    def test_loss_not_cancel(self):
        with self.s.db() as c:
            c.execute("INSERT INTO depth VALUES (?,?,NULL,?)",
                (P,T+8,pack({"buy":[["99","0.1"]],"sell":[["101","2"]]})))
        self.assertEqual(self.get("liquidity/history").json()["data"][0]["rapid_depth_loss"],["buy"])
        with self.s.db() as c:
            c.execute("INSERT INTO gaps VALUES (?,?,?,?,NULL)",(P,T+5,"中断",T+7))
        self.assertNotIn("rapid_depth_loss",self.get("liquidity/history").json()["data"][0])

    def test_product_defaults(self):
        with patch.dict(os.environ,{"ZFLOW_LARGE_SIZE_AAA_USD":"150"}):
            self.assertEqual(self.get("research").json()["data"]["orders"]["total"],2)
            self.assertIsNone(self.get("flow",product="BBB-USD").json()["thresholds"]["quantity"])

    def test_large_window(self):
        from backend.rollup import refresh
        with self.s.db() as db:
            db.executemany("INSERT INTO trades VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                ((P,str(i),"2026-01-01T00:01:10.000000Z","sell","buy","1","1",
                  None,None,"rest",1) for i in range(10,50011)))
        self.assertEqual(self.get("flow").status_code,413)
        terminal = self.get("terminal",recent=True).json()["data"]
        self.assertEqual(len(terminal["trades"]),100)
        self.assertEqual(terminal["flow"]["count"],50004)
        self.assertEqual(terminal["flow"]["cvd"],"50031.03")
        with self.s.db() as db:
            while refresh(db):
                pass
        r = self.get("agent/market",minimum=2).json()["data"]
        self.assertEqual(r["flow"]["count"],50004)
        self.assertEqual(r["flow"]["cvd"],"50031.03")
        self.assertIsNone(r["filtered"])
        self.assertIsNone(r["active_orders"])
