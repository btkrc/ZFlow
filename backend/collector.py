"""匿名行情采集，每个市场独立重连，所有市场共用 REST 调度。"""
import asyncio
import logging
import os
import shutil
import time
from decimal import Decimal
from pathlib import Path
from urllib.error import HTTPError

from .orderbook import AggregatedBook
from .runtime import Runtime


def setting(name, default, minimum, maximum):
    value = int(os.getenv("ZFLOW_" + name, default))
    if not minimum <= value <= maximum:
        raise ValueError(f"{name} 超出配置范围")
    return value


def market(name, p, default):
    return os.getenv("ZFLOW_"+name+"_"+p.replace("-", "_"), os.getenv("ZFLOW_"+name, default))


class Rest:
    def __init__(self, api, store):
        self.api, self.store = api, store
        self.lock = asyncio.Lock()
        self.next_request = 0
        self.budget = setting("L3_BUDGET", 8, 1, 12)
        self.cooldown = setting("L3_COOLDOWN", 600, 300, 86400)

    async def request(self, fn, *args):
        try:
            await asyncio.sleep(max(0,self.next_request-time.monotonic()))
            self.next_request = time.monotonic()+0.25
            return await asyncio.to_thread(fn,*args)
        except HTTPError as exc:
            if exc.code in (403,429):
                retry = exc.headers.get("Retry-After","")
                await asyncio.to_thread(self.store.rate_limit,max(3600,int(retry) if retry.isdigit() else 0))
            raise

    async def poll(self, p, triggered):
        interval = max(self.cooldown,int(market("L3_SECONDS",p,"1800")))
        page = 250
        while True:
            try:
                async with self.lock:
                    if not await asyncio.to_thread(self.store.blocked):
                        hole = await asyncio.to_thread(self.store.missing,p)
                        if hole:
                            try:
                                rows = await self.request(self.api.trades,p,hole[1]+1,page)
                                count = await asyncio.to_thread(self.store.repair,p,rows)
                                logging.warning("%s 缺号 %s 本次补入 %d",p,hole,count)
                            except HTTPError:
                                raise
                            except Exception as exc:
                                page = max(50,page//2)
                                logging.warning("%s 补偿失败 %r 下页上限 %d",p,exc,page)
                        reason = "事件" if triggered.is_set() else "定时"
                        triggered.clear()
                        key = await asyncio.to_thread(self.store.reserve,p,reason,interval,
                                                      self.cooldown,self.budget,time.time())
                        if key:
                            try:
                                snap = await self.request(self.api.snapshot,p)
                                size = await asyncio.to_thread(self.store.finish,key,snap)
                                logging.info("%s L3 %s %d 单 压缩 %d 字节",p,reason,len(snap.orders),size)
                                del snap
                            except asyncio.CancelledError:
                                await asyncio.to_thread(self.store.finish,key,None,"服务中止采样")
                                raise
                            except Exception as exc:
                                await asyncio.to_thread(self.store.finish,key,None,repr(exc))
                                raise
            except Exception as exc:
                logging.warning("%s REST 异常 %r",p,exc)
                await asyncio.sleep(30)
            try:
                await asyncio.wait_for(triggered.wait(),5)
                await asyncio.sleep(1)
            except asyncio.TimeoutError:
                pass


async def read_feed(api,p,q):
    last = time.monotonic()
    async for e in api.events(p):
        if e.kind == "heartbeat":
            last = time.monotonic()
        if time.monotonic()-last > 20:
            raise TimeoutError("心跳超时")
        if q.full() or getattr(q,"payload",0)+len(e.raw)>32*1024**2:
            raise OverflowError("事件队列溢出")
        q.payload = getattr(q,"payload",0)+len(e.raw)
        q.put_nowait((time.time(),e))
    raise ConnectionError("行情流结束")


async def session(api,store,p,triggered,stop):
    q = asyncio.Queue(setting("QUEUE",4096,1,16384))
    book = AggregatedBook(p)
    threshold = Decimal(market("TRIGGER_QUOTE",p,"0"))
    interval = setting("INTERVAL",5,1,3600)
    start = report = time.monotonic()
    cpu = peak = count = received = compressed = frame = 0
    reader = asyncio.create_task(read_feed(api,p,q))
    try:
        while True:
            if stop.is_set() and not reader.done():
                reader.cancel()
            if q.empty() and reader.done():
                if reader.cancelled():
                    return
                reader.result()
            await asyncio.sleep(.1)
            peak = max(peak,q.qsize())
            if not book.ready and time.monotonic()-start>25:
                raise TimeoutError("聚合快照超时")
            if q.empty():
                continue
            rows = [q.get_nowait() for _ in range(min(512,q.qsize()))]
            q.payload -= sum(len(e.raw) for _,e in rows)
            before = time.thread_time()
            for ts,e in rows:
                change = book.apply(e)
                if threshold>0 and (change>=threshold or
                    (e.kind=="match" and e.trade.price*e.trade.size>=threshold)):
                    triggered.set()
                received += len(e.raw.encode())
            now = time.monotonic()
            depth = None
            if book.ready and now-frame >= interval:
                depth = book.depth()
                frame = now
            cpu += time.thread_time()-before
            compressed += await asyncio.to_thread(store.save,p,rows,depth)
            count += len(rows)
            if now-report>=10 or stop.is_set():
                levels = sum(map(len,book.levels.values()))
                metrics = (p,time.time(),now-report,count,received,compressed,levels,peak,cpu)
                await asyncio.to_thread(store.usage,metrics)
                logging.info("%s %.1fs 消息 %d 输入 %d 压缩 %d 档位 %d 队列峰值 %d 处理CPU %.4fs",
                             p,now-report,count,received,compressed,levels,peak,cpu)
                report = now
                peak = count = received = compressed = cpu = 0
    finally:
        reader.cancel()
        await asyncio.gather(reader,return_exceptions=True)
        if count:
            await asyncio.to_thread(store.usage,(p,time.time(),time.monotonic()-report,count,
                                    received,compressed,sum(map(len,book.levels.values())),peak,cpu))


async def collect(rest,p,stop):
    store = rest.store
    await asyncio.to_thread(store.recover_start,p)
    trigger = asyncio.Event()
    sample = asyncio.create_task(rest.poll(p,trigger))
    delay = 1
    try:
        while not stop.is_set():
            start = time.monotonic()
            reason = "服务停止或暂停"
            try:
                await session(rest.api,store,p,trigger,stop)
            except Exception as exc:
                reason = repr(exc)
                logging.error("%s 数据缺口 %s",p,reason)
            finally:
                await asyncio.to_thread(store.gap,p,reason)
            if time.monotonic()-start>60:
                delay = 1
            try:
                await asyncio.wait_for(stop.wait(),delay)
            except asyncio.TimeoutError:
                delay = min(delay*2,120)
    finally:
        sample.cancel()
        await asyncio.gather(sample,return_exceptions=True)


async def serve(api,store,shutdown):
    rest = Rest(api,store)
    tasks = {}
    runtime = Runtime()
    reserve = setting("RESERVE_MB",2048,64,100000)*1024**2
    cap = setting("CAP_MB",30000,64,1000000)*1000000
    path = Path(store.path)
    try:
        while not shutdown.is_set():
            monitors = await asyncio.to_thread(store.monitors)
            active = [p for p,state in monitors.items() if state=="active"]
            if len(active)>store.limit:
                raise RuntimeError("已启用监控超过配置上限")
            size = 0
            for suffix in ("","-wal","-shm"):
                try:
                    size += Path(str(path)+suffix).stat().st_size
                except FileNotFoundError:
                    pass
            if shutil.disk_usage(path.parent).free<reserve or size>=cap:
                logging.error("存储不足或超过软上限，暂停采集，保留历史")
                active = []
            elif time.monotonic()-runtime.clock>=10 or not runtime.started:
                await asyncio.to_thread(runtime.report,store,True)
            for p in list(tasks):
                stop,task = tasks[p]
                if p not in active or task.done():
                    stop.set()
                    await task
                    del tasks[p]
            for p in active:
                if p not in tasks:
                    trigger = Decimal(market("TRIGGER_QUOTE",p,"0"))
                    if not trigger.is_finite() or trigger<0:
                        raise ValueError("触发金额非法")
                    int(market("L3_SECONDS",p,"1800"))
                    stop = asyncio.Event()
                    tasks[p] = stop,asyncio.create_task(collect(rest,p,stop))
            try:
                await asyncio.wait_for(shutdown.wait(),2)
            except asyncio.TimeoutError:
                pass
    finally:
        for stop,task in tasks.values():
            stop.set()
        await asyncio.gather(*(task for _,task in tasks.values()))
        await asyncio.to_thread(runtime.report,store,False)
