"""本机终端的有界行情切片及运行状态，不创建交易所长连接。"""
from collections import OrderedDict
from decimal import Decimal as D, ROUND_CEILING, ROUND_FLOOR
from heapq import nsmallest
from functools import lru_cache
import json
import os
import shutil
import time
import zlib

from .coinbase import Coinbase
from .runtime import process_memory
from .queries import BudgetError, connect, epoch, iso, unpack

START = time.monotonic()
_cpu = (START,time.process_time())
_public = OrderedDict()


def system_status(path):
    global _cpu
    now = time.time()
    clock,cpu = time.monotonic(),time.process_time()
    load = 100*(cpu-_cpu[1])/max(.001,clock-_cpu[0])
    _cpu = (clock,cpu)
    disk = shutil.disk_usage(path.parent)
    size = 0
    for suffix in ("","-wal","-shm"):
        try:
            size += os.stat(str(path)+suffix).st_size
        except FileNotFoundError:
            pass
    markets = []
    collector = None
    with connect(path) as c:
        if c.execute("SELECT 1 FROM sqlite_master WHERE name='collector_runtime'").fetchone():
            row = c.execute("SELECT ts,uptime,cpu,memory,running FROM collector_runtime WHERE id=1").fetchone()
            if row:
                collector = dict(ts=row[0],uptime=row[1],cpu=row[2],memory=row[3],
                                 running=bool(row[4]) if now-row[0]<25 or not row[4] else None)
        for p,state in c.execute("SELECT product,state FROM monitors WHERE state!='removed' ORDER BY product LIMIT 100"):
            last = c.execute("SELECT ts FROM checkpoint WHERE product=?",(p,)).fetchone()
            usage = c.execute("""SELECT ts,messages,seconds FROM usage WHERE product=?
                                 ORDER BY ts DESC LIMIT 1""",(p,)).fetchone()
            gap = c.execute("""SELECT start,reason,recovered FROM gaps WHERE product=?
                               ORDER BY start DESC LIMIT 1""",(p,)).fetchone()
            beat = c.execute("""SELECT ts FROM events WHERE product=? AND ts>=? AND kind='heartbeat'
                               ORDER BY ts DESC LIMIT 1""",(p,now-25)).fetchone()
            active = bool(last and now-last[0]<25 and state=="active" and (not gap or gap[2]))
            rate = usage[1]/usage[2] if active and usage and usage[2] and now-usage[0]<40 else None
            markets.append(dict(product=p,state=state,last=last and last[0],active=active,
                                heartbeat=beat and beat[0],rate=rate,gap=gap))
    return dict(collector=collector,now=now,uptime=clock-START,cpu=load,memory=process_memory(),database=size,
                disk_total=disk.total,disk_used=disk.used,markets=markets)


def public(p,preview):
    key = (p,preview)
    now = time.time()
    if key in _public and now-_public[key]["ts"]<30:
        return _public[key]
    api = Coinbase()
    stats = api.stats(p)
    data = dict(ts=now,last=stats.last,volume=stats.volume,
                change=(stats.last/stats.open-1)*100 if stats.open else None,trades=[])
    if preview:
        data["trades"] = [dict(id=t.id,ts=epoch(t.time),side=t.taker,price=t.price,
                                size=t.size,value=t.price*t.size) for t in api.trades(p,limit=30)]
    _public[key] = data
    if len(_public)>32:
        _public.popitem(last=False)
    return data


def aggregate(book,step,quote,count,threshold):
    output = {}
    for side,levels in book.items():
        mode = ROUND_FLOOR if side=="buy" else ROUND_CEILING
        grouped = {}
        depth = sum((q for _,q in levels),D(0))
        for p,q in levels:
            key = (p/step).to_integral_value(rounding=mode)*step if step else p
            pair = grouped.setdefault(key,[D(0),D(0)])
            pair[0] += q
            pair[1] += p*q
        rows = []
        running = D(0)
        for p,(qty,value) in list(grouped.items())[:count]:
            size = value if quote else qty
            running += size
            rows.append(dict(price=p,size=size,total=running,wall=threshold.matches(qty,value,depth)))
        output[side] = rows
        output[side+"_depth"] = depth
    return output


def terminal(w,step,quote,count):
    book = book_error = None
    try:
        stamp,levels = w.latest()
    except LookupError as exc:
        book_error = str(exc)
    else:
        book = aggregate(levels,step,quote,count,w.threshold)
        bid,ask = (levels[s][0][0] if levels[s] else None for s in ("buy","sell"))
        book.update(ts=stamp,bid=bid,ask=ask,spread=ask-bid if bid and ask else None)
    changes = []
    for ts,raw in w.c.execute("""SELECT ts,raw FROM events WHERE product=? AND ts>=? AND ts<?
              AND kind='l2update' ORDER BY ts DESC,rowid DESC LIMIT 40""",(w.p,w.start,w.end)):
        for side,p,q in reversed(json.loads(zlib.decompress(raw))["changes"]):
            changes.append(dict(ts=ts,side=side,price=p,size=q,value=D(p)*D(q),large=w.threshold.matches(D(q),D(p)*D(q))))
            if len(changes)>=100:
                break
        if len(changes)>=100:
            break
    samples = [dict(ts=t,venue=v,status=s,sequence=n) for t,v,s,n in w.c.execute(
        """SELECT started,venue_time,status,sequence FROM samples WHERE product=? AND started>=?
        AND started<? ORDER BY started DESC LIMIT 40""",(w.p,w.start,w.end))]
    rows = []
    scanned = 0
    for tid,stamp,side,p,q,maker,taker in w.c.execute("""SELECT id,ts,taker,price,size,maker_id,taker_id
                FROM trades WHERE product=? AND ts>=? AND ts<? ORDER BY ts DESC,rowid DESC LIMIT 1001""",
                (w.p,iso(w.start),iso(int(w.end)+1))):
        scanned += 1
        ts = epoch(stamp)
        if w.start<=ts<w.end:
            rows.append(dict(id=tid,ts=ts,side=side,price=p,size=q,value=D(p)*D(q),maker=maker,taker=taker,
                             large=w.threshold.matches(D(q),D(p)*D(q))))
    flow = None
    try:
        flow = w.order_flow()["filtered"]["fills"]
    except BudgetError:
        pass
    return dict(book=book,book_error=book_error,changes=changes,samples=samples,trades=rows[:1000],
                limited=scanned>1000,flow=flow)


def top_levels(blob):
    levels = unpack(blob)
    return {side:nsmallest(100,levels[side],key=lambda pair:sign*D(pair[0]))
            for side,sign in (("buy",-1),("sell",1))}


# 只复用内容完全一致的已提交帧。压缩键最多约 14 MiB，不缓存完整解压深度。
cached_levels = lru_cache(maxsize=28)(top_levels)


def replay(w):
    # 分页读取最近的真实深度帧，不插值或填零。限制单次解压工作量。
    result = []
    for ts,blob in w.c.execute("""SELECT ts,levels FROM depth WHERE product=? AND ts>=? AND ts<?
             ORDER BY ts DESC LIMIT ? OFFSET ?""",(w.p,w.start,w.end,min(w.limit,24),w.offset)):
        w.check()
        levels = cached_levels(blob) if len(blob)<=512*1024 else top_levels(blob)
        result.append(dict(ts=ts,**levels))
    if result:
        # 较旧页面止于下一帧，避免边界重复。最新页止于查询截止时间。
        newer = w.c.execute("""SELECT min(ts) FROM depth WHERE product=? AND ts>? AND ts<?""",
                            (w.p,result[0]["ts"],w.end)).fetchone()[0]
        result[0]["until"] = newer or w.end
    return result


def evidence(w,oid):
    """仅返回交易所原始消息中真的含有该 ID 的公开成交，按接收时间检索。"""
    rows = []
    scanned = 0
    for ts,raw in w.c.execute("""SELECT ts,raw FROM events WHERE product=? AND ts>=? AND ts<?
            AND kind IN ('match','last_match') ORDER BY ts DESC,rowid DESC LIMIT 10001""",
            (w.p,w.start,w.end)):
        scanned += 1
        if scanned>10000:
            break
        if scanned%500==0:
            w.check()
        msg = json.loads(zlib.decompress(raw))
        if oid in (msg.get("maker_order_id"),msg.get("taker_order_id")):
            rows.append(dict(received=ts,message=msg))
    return dict(items=rows[w.offset:w.offset+w.limit],total_in_scan=len(rows),limited=scanned>10000)


def overlay(w,frames):
    """翻页时只查所选帧区间，避免把窗口末尾的成交画到较早的页面。"""
    if not frames:
        return [],False
    start,end = frames[-1]["ts"],frames[0]["until"]
    scanned = 0
    rows = []
    for tid,stamp,side,p,q in w.c.execute("""SELECT id,ts,taker,price,size
        FROM trades WHERE product=? AND ts>=? AND ts<? ORDER BY ts DESC,rowid DESC LIMIT 1501""",
        (w.p,iso(start),iso(int(end)+1))):
        ts = epoch(stamp)
        scanned += 1
        if start<=ts<end and D(p)*D(q)>=w.minimum:
            rows.append(dict(ts=ts,id=tid,side=side,price=p,size=q,value=D(p)*D(q),large=w.threshold.matches(D(q),D(p)*D(q))))
    return rows[:1000],scanned>1500 or len(rows)>1000
