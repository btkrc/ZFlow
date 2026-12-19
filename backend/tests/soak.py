"""本机隔离联调。只生成明确标识的测试行情，不读取用户数据库或连接交易所。"""
import argparse
import asyncio
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile
import threading
import time
from urllib.request import urlopen

import uvicorn

from unittest.mock import patch
from backend.api import create_app
from backend.coinbase import event
from backend.collector import serve
from backend.models import Order, OrderBookSnapshot
from backend.runtime import process_memory
from backend.storage import Store
from decimal import Decimal as D

PRODUCTS = ("DEMO-USD","TEST-USD")


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00","Z")


class Feed:
    def __init__(self):
        self.ids = dict.fromkeys(PRODUCTS,0)

    def snapshot(self,p):
        orders = {i:Order(i,s,D(price),D(20)) for i,s,price in
                  [("b1","buy",99),("a1","sell",101),("b2","buy",98),("a2","sell",102)]}
        return OrderBookSnapshot(p,1,orders,stamp())

    async def events(self,p):
        def message(kind,**kw):
            return event(p,json.dumps(dict(product_id=p,type=kind,**kw)))
        yield message("snapshot",bids=[["99","20"],["98","20"]],asks=[["101","20"],["102","20"]])
        while True:
            for _ in range(10 if p==PRODUCTS[0] else 1):
                self.ids[p] += 1
                n = self.ids[p]
                buy = n%3!=0
                yield message("match",trade_id=n,time=stamp(),side="sell" if buy else "buy",
                              maker_order_id="a1" if buy else "b1",taker_order_id="t"+str(n),
                              size="0.00000001",price="101" if buy else "99")
            yield message("heartbeat",last_trade_id=n)
            yield message("l2update",changes=[["buy","99",str(10+n%11)]])
            await asyncio.sleep(.2)


async def run(seconds,port):
    for key in list(os.environ):
        if key.startswith("ZFLOW_"):
            del os.environ[key]
    os.environ.update(ZFLOW_DEFAULT=PRODUCTS[0],ZFLOW_LARGE_SIZE_DEMO_USD="10")
    with tempfile.TemporaryDirectory(prefix="zflow-soak-") as tmp:
        path = Path(tmp)/"isolated.sqlite"
        store = Store(path,",".join(PRODUCTS),2)
        feed = Feed()
        stop = asyncio.Event()
        server = uvicorn.Server(uvicorn.Config(create_app(path),host="127.0.0.1",port=port,log_level="warning"))
        worker = threading.Thread(target=server.run,daemon=True)
        worker.start()
        task = asyncio.create_task(serve(feed,store,stop))
        start = time.monotonic()
        cpu = time.process_time()
        def query(route):
            t = time.perf_counter()
            with urlopen(f"http://127.0.0.1:{port}/api/v1/{route}?product=DEMO-USD&period=1m",timeout=15) as r:
                data = json.load(r)
            assert data["product"]==PRODUCTS[0]
            return round((time.perf_counter()-t)*1000,2)
        try:
            while time.monotonic()-start<seconds:
                await asyncio.sleep(min(10,seconds))
                if not worker.is_alive() or task.done():
                    raise RuntimeError("服务提前退出")
                timings = {}
                for route in ("terminal","replay"):
                    timings[route] = await asyncio.to_thread(query,route)
                wal = Path(str(path)+"-wal")
                try:
                    size = wal.stat().st_size
                except FileNotFoundError:
                    size = 0
                print(json.dumps(dict(seconds=round(time.monotonic()-start,2),cpu_seconds=round(time.process_time()-cpu,3),
                                      rss=process_memory(),db=path.stat().st_size,wal=size,ms=timings)),flush=True)
        finally:
            stop.set()
            server.should_exit = True
            await task
            worker.join(15)
        with store.db() as db:
            assert db.execute("PRAGMA integrity_check").fetchone()==("ok",)
            for p in PRODUCTS:
                n = db.execute("SELECT count(*) FROM trades WHERE product=?",(p,)).fetchone()[0]
                assert n==feed.ids[p] and n>0 and not store.missing(p),(p,n,feed.ids[p])
                print(p,n,flush=True)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description="独立临时库的持续写入与回环 HTTP 压测")
    parser.add_argument("--seconds",type=int,default=600)
    parser.add_argument("--port",type=int,default=18766)
    args = parser.parse_args()
    if args.seconds<=0:
        parser.error("运行时长必须为正数")
    # 浏览器联调也不得将模拟交易对发送到外网。
    with patch("backend.api.Coinbase.get",side_effect=RuntimeError("隔离测试未接入公开 REST")):
        asyncio.run(run(args.seconds,args.port))

