"""人工边界事件与匿名接口实测样本回归。"""
import asyncio
import json
from decimal import Decimal
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from backend.coinbase import event, trade, Coinbase
from backend.collector import read_feed, session, Rest
from backend.storage import Store
from backend.orderbook import AggregatedBook

P = "ALEO-USD"
B = "BTC-USD"


def msg(kind,p=P,**fields):
    return event(p,json.dumps(dict(type=kind,product_id=p,**fields)))


def match(n,m="m",t="t",p=P):
    return msg("match",p,trade_id=n,maker_order_id=m,taker_order_id=t,
               time=f"2026-01-01T00:00:{n:02d}Z",side="buy",size="0.00000008",price="44203.44")


class Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"test.db"
        self.s = Store(self.path,P,2)

    def save(self,*events):
        self.s.save(P,[(time.time()-4,e) for e in events])

    def test_public_sample(self):
        e = msg("last_match", trade_id=11740521,side="sell",size="1104.93",
                price="0.017167",time="2026-12-18T14:24:40.244862Z",
                maker_order_id="78ee1763-4412-4d96-bad9-624c57c413b4",
                taker_order_id="1a862385-2cbe-4b85-92f4-59e71279a094",sequence=641902931)
        self.assertEqual(e.trade.taker,"buy")
        self.assertEqual(e.trade.price,Decimal("0.017167"))
        self.save(e,e)
        self.assertEqual(self.s.stats(P,10)["逐笔"]["组数"],1)

    def test_subscription(self):
        event(P,json.dumps(dict(type="subscriptions",channels=[
            dict(name=k,product_ids=[P]) for k in ("level2_50","matches","heartbeat")])))
        with self.assertRaises(ConnectionError):
            event(P,'{"type":"subscriptions","channels":[]}')

    def test_absolute(self):
        b = AggregatedBook(P)
        e = msg("l2update",changes=[["buy","1","3"]])
        with self.assertRaises(ValueError):
            b.apply(e)
        b.apply(msg("snapshot",bids=[["1","7"]],asks=[]))
        self.assertEqual(b.apply(e),4)
        self.assertEqual(b.apply(e),0)
        b.apply(msg("l2update",changes=[["buy","1","0"]]))
        self.assertEqual(b.depth()["buy"],[])
        with self.assertRaises(ValueError):
            b.apply(match(1,p=B))

    def test_ids(self):
        self.save(match(1),match(2,t="t2"),match(3,m="m2"),match(3,m="m2"))
        stats = self.s.stats(P,10)
        self.assertEqual(stats["逐笔"]["组数"],3)
        self.assertEqual(stats["挂单"]["明细"]["m"]["成交量"],Decimal("0.00000016"))
        self.assertEqual(stats["主动订单"]["明细"]["t"]["成交额"],Decimal("0.0070725504"))
        self.assertEqual(stats["主动订单"]["明细"]["t"]["方向"],"sell")
        self.s.save(B,[(time.time(),match(1,p=B))])
        self.assertEqual(self.s.stats(B,10)["逐笔"]["组数"],1)

    def test_missing(self):
        self.save(match(1),match(5),match(4),msg("heartbeat",last_trade_id=6))
        self.assertEqual(self.s.missing(P),(6,6))
        self.save(match(6))
        self.assertEqual(self.s.missing(P),(2,3))
        rest = [trade(P,dict(trade_id=n,side="buy",price="44203.44",size="0.00000008",
                              time="2026-01-01T00:00:02Z")) for n in (2,3)]
        self.assertEqual(self.s.repair(P,rest),2)
        self.assertIsNone(self.s.missing(P))
        self.assertEqual(self.s.stats(P,10)["关联缺失"],2)
        self.save(match(3))
        self.assertEqual(self.s.stats(P,10)["关联缺失"],1)
        self.assertEqual(self.s.stats(P,10)["逐笔"]["组数"],6)

    def test_gaps(self):
        self.save(match(1))
        self.s.recover_start(P)
        self.save(msg("heartbeat",last_trade_id=3))
        with self.s.db() as c:
            self.assertIsNone(c.execute("SELECT recovered FROM gaps").fetchone()[0])
        self.save(msg("snapshot",bids=[],asks=[]))
        with self.s.db() as c:
            self.assertIsNotNone(c.execute("SELECT recovered FROM gaps").fetchone()[0])
        self.assertEqual(self.s.missing(P),(2,3))

    def test_monitors(self):
        self.s.change(B,"add")
        with self.assertRaises(ValueError):
            self.s.change("ETH-USD","add")
        self.s.change(P,"pause")
        self.assertEqual(Store(self.path,P,2).monitors()[P],"paused")
        self.s.change(P,"resume")
        self.save(match(1))
        self.s.change(P,"remove")
        self.assertNotIn(P,Store(self.path,P,2).monitors())
        self.assertEqual(self.s.stats(P,10)["逐笔"]["组数"],1)

    def test_budget(self):
        def reserve(p,t,r="事件"):
            return self.s.reserve(p,r,1800,600,2,t)
        key = reserve(P,1,"定时")
        self.s.finish(key,error="截断")
        self.assertFalse(reserve(B,10))
        self.assertFalse(reserve(P,500))
        self.assertFalse(reserve(P,601,"定时"))
        self.assertTrue(reserve(P,601))
        self.assertFalse(reserve(B,701))
        self.assertTrue(reserve(B,3602))
        self.s.rate_limit(3600)
        self.assertTrue(self.s.blocked())

    def test_sample(self):
        api = Coinbase()
        api.get = lambda path: dict(sequence=10,bids=[["1","2","a"]],asks=[],time="t")
        self.s.gap(P,"中断")
        key = self.s.reserve(P,"事件",600,300,5,time.time())
        self.s.finish(key,api.snapshot(P))
        with self.s.db() as c:
            self.assertEqual(c.execute("SELECT venue_time FROM samples").fetchone()[0],"t")
            self.assertIsNone(c.execute("SELECT recovered FROM gaps").fetchone()[0])

    def test_overflow(self):
        class Feed:
            async def events(self,p):
                yield match(1)
                yield match(2)
        with self.assertRaises(OverflowError):
            asyncio.run(read_feed(Feed(),P,asyncio.Queue(1)))

    def test_trigger_disconnect(self):
        class Feed:
            async def events(self,p):
                yield msg("snapshot",bids=[],asks=[])
                yield msg("l2update",changes=[["sell","10","5"]])
                raise ConnectionError("模拟断线")
        trigger = asyncio.Event()
        with patch.dict(os.environ,{"ZFLOW_TRIGGER_QUOTE":"50"}):
            with self.assertRaises(ConnectionError):
                asyncio.run(session(Feed(),self.s,P,trigger,asyncio.Event()))
        self.assertTrue(trigger.is_set())
        with self.s.db() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM depth").fetchone()[0],1)

    def test_status(self):
        self.s.usage((P,time.time(),10,50,1000,300,10,2,.05))
        self.assertEqual(self.s.status(P)["压缩载荷每秒字节"],30)
        self.assertIsNone(self.s.status(B)["压缩载荷每秒字节"])

    def test_auto_reconnect(self):
        from backend.collector import collect
        stop = asyncio.Event()
        class Feed:
            calls = 0
            async def events(self,p):
                self.calls += 1
                yield msg("snapshot",bids=[["1",str(self.calls)]],asks=[])
                if self.calls == 1:
                    raise ConnectionError("连接断开")
                stop.set()
                await asyncio.sleep(10)
        self.s.reserve(P,"定时",600,300,2,time.time())
        feed = Feed()
        async def check():
            await asyncio.wait_for(collect(Rest(feed,self.s),P,stop),5)
        with self.assertLogs(level="ERROR"):
            asyncio.run(check())
        with self.s.db() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM gaps WHERE recovered IS NOT NULL").fetchone()[0],1)
            self.assertEqual(c.execute("SELECT count(*) FROM depth").fetchone()[0],2)

    def test_rate_limit(self):
        from urllib.error import HTTPError
        def denied():
            raise HTTPError("https://example.invalid",429,"",{"Retry-After":"7200"},None)
        with self.assertRaises(HTTPError):
            asyncio.run(Rest(None,self.s).request(denied))
        self.assertFalse(self.s.reserve(P,"定时",600,300,8,time.time()+4000))

    def test_truncated_response(self):
        from unittest.mock import MagicMock
        response = MagicMock()
        response.__enter__.return_value = response
        response.headers = {"Content-Length":"50"}
        response.read1.side_effect = [b"{}",b""]
        with patch("backend.coinbase.urlopen",return_value=response):
            with self.assertRaises(ValueError):
                Coinbase().snapshot(P)

    def test_budget_restart(self):
        self.assertTrue(self.s.reserve(P,"事件",1800,600,1,10))
        reopened = Store(self.path,P,2)
        self.assertFalse(reopened.reserve(B,"定时",1800,600,1,200))

    def test_l3_unsuccessful_no_recovery(self):
        self.s.gap(P,"重连")
        key = self.s.reserve(P,"定时",1800,600,2,time.time())
        self.s.finish(key,error="超时")
        self.assertIsNone(self.s.status(P)["最近中断"][2])
        self.assertEqual(self.s.status(P)["最近三级采样"][1],"超时")
