"""只读窗口查询。计算量超过预算时拒绝或明确报告，禁止静默截断统计。"""
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal as D, getcontext
import hashlib
import json
from pathlib import Path
import sqlite3
import time
import zlib

from .analytics import flow, liquidity, sorted_book
from .patterns import patterns
from .coinbase import event
from .orderbook import AggregatedBook


class BudgetError(ValueError):
    pass


def epoch(value):
    # 兼容交易所纳秒格式和 Python 3.10 的 ISO 时间解析。
    base, _, frac = value.removesuffix("Z").partition(".")
    return datetime.fromisoformat(base).replace(tzinfo=timezone.utc).timestamp()+float("0."+(frac or "0"))


def iso(ts):
    return datetime.fromtimestamp(ts,timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")


def unpack(blob):
    decoder = zlib.decompressobj()
    raw = decoder.decompress(blob,32*1024**2)
    if not decoder.eof or decoder.unused_data:
        raise BudgetError("压缩数据异常或超出解压上限")
    return json.loads(raw)


def page(rows,offset,limit):
    return dict(total=len(rows),offset=offset,items=rows[offset:offset+limit])


@contextmanager
def connect(path):
    getcontext().prec = 60
    c = sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro",uri=True,timeout=1,check_same_thread=False)
    deadline = time.monotonic()+10
    c.set_progress_handler(lambda: int(time.monotonic()>deadline),10000)
    try:
        c.execute("BEGIN")
        yield c
    finally:
        c.close()


class Window:
    def __init__(self,c,p,start,end,threshold,minimum,bucket,limit,offset):
        self.c,self.p,self.start,self.end = c,p,start,end
        self.threshold,self.minimum,self.bucket = threshold,minimum,bucket
        self.limit,self.offset = limit,offset
        self.deadline = time.monotonic()+10
        self.gaps = c.execute("""SELECT start,recovered FROM gaps WHERE product=? AND start<?
            AND (recovered IS NULL OR recovered>?) ORDER BY start LIMIT 1001""",(p,end,start)).fetchall()
        if len(self.gaps)>1000:
            raise BudgetError("中断过多，请缩短时间范围")
        self.rows = None

    def check(self):
        if time.monotonic()>self.deadline:
            raise BudgetError("超过十秒查询预算，请缩小范围")

    def coverage(self):
        holes = self.c.execute("""SELECT coalesce(sum(hi-lo+1),0) FROM holes
            WHERE product=? AND resolved IS NULL""",(self.p,)).fetchone()[0]
        latest = self.c.execute("SELECT ts FROM checkpoint WHERE product=?",(self.p,)).fetchone()
        samples = self.c.execute("""SELECT count(*),count(data) FROM samples
            WHERE product=? AND started>=? AND started<?""",(self.p,self.start,self.end)).fetchone()
        frames = self.c.execute("""SELECT min(ts),max(ts),count(*) FROM depth
            WHERE product=? AND ts>=? AND ts<?""",(self.p,self.start,self.end)).fetchone()
        return dict(gaps=page(self.gaps,self.offset,self.limit),pending_trade_ids_market=holes,
                    last_checkpoint=latest[0] if latest else None,l3_attempts=samples[0],l3_received=samples[1],
                    first_frame=frames[0],last_frame=frames[1],frame_count=frames[2],
                    limitation="仅统计已观察数据，窗口外和中断期间不可补推；待补数量为该市场全局值，L2 无逐事件序列。")

    def trades(self,paginated=False):
        if self.rows is not None and not paginated:
            return self.rows
        # 先用覆盖索引判定明显超限的窗口，避免构造五万个最终要丢弃的对象。
        bounds = (self.p,iso(self.start),iso(int(self.end)+1))
        if self.c.execute("""SELECT 1 FROM trades WHERE product=? AND ts>=? AND ts<?
                          LIMIT 1 OFFSET 50000""",bounds).fetchone():
            raise BudgetError("超过五万笔明细，请缩短范围或使用分钟汇总")
        rows = []
        cursor = self.c.execute("""SELECT id,ts,taker,price,size,maker_id,taker_id,source,missing_link
            FROM trades WHERE product=? AND ts>=? AND ts<? ORDER BY ts, rowid LIMIT 50001""",
            bounds)
        for n,(tid,stamp,side,price,size,maker,taker,source,missing) in enumerate(cursor):
            if n>=50000:
                raise BudgetError("超过五万笔明细，请缩短范围或使用分钟汇总")
            ts = epoch(stamp)
            if self.start<=ts<self.end:
                p,q = D(price),D(size)
                rows.append(dict(id=tid,time=stamp,ts=ts,side=side,price=p,size=q,value=p*q,
                                 maker_id=maker,taker_id=taker,source=source,missing_link=bool(missing)))
        rows.sort(key=lambda r:(r["ts"],int(r["id"])))
        self.rows = rows
        return page(rows,self.offset,self.limit) if paginated else rows

    def order_flow(self):
        result = flow(self.trades(),self.threshold,self.minimum,D(str(self.end-self.start)),self.bucket)
        for key in ("raw","filtered"):
            if isinstance(result[key]["series"],list):
                result[key]["series"] = page(result[key]["series"],self.offset,self.limit)
        return result

    def frames(self,latest=False):
        args = (self.p,self.start,self.end,1 if latest else min(20,self.limit),0 if latest else self.offset)
        for ts,blob in self.c.execute("""SELECT ts,levels FROM depth WHERE product=? AND ts>=?
                AND ts<? ORDER BY ts DESC LIMIT ? OFFSET ?""",args):
            self.check()
            yield ts,sorted_book(unpack(blob))

    def latest(self):
        row = next(self.frames(True),None)
        if row is None:
            raise LookupError("窗口内无聚合盘口")
        ts,levels = row
        if any(a>=ts and (b is None or b>ts) for a,b in self.gaps):
            raise LookupError("盘口发生中断，尚无有效新帧")
        book = AggregatedBook(self.p)
        book.ready = True
        book.levels = {side:dict(values) for side,values in levels.items()}
        updates = self.c.execute("""SELECT ts,kind,raw FROM events
                        WHERE product=? AND ts>? AND ts<? AND kind IN ('snapshot','l2update')
                        ORDER BY ts,rowid LIMIT 5001""",(self.p,ts,self.end))
        for i,(stamp,kind,raw) in enumerate(updates):
            if i>=5000:
                raise BudgetError("增量超过预算，请等待下一帧")
            self.check()
            book.apply(event(self.p,zlib.decompress(raw).decode()))
            ts = stamp
        return ts,{s:sorted(v.items(),reverse=s=="buy") for s,v in book.levels.items()}

    def history(self,heatmap=False):
        out = []
        for ts,book in self.frames():
            item = dict(ts=ts)
            if heatmap:
                item.update({s:levels[:100] for s,levels in book.items()})
            else:
                item.update(liquidity(book,self.threshold))
            out.append(item)
        if not heatmap:
            for later,earlier in zip(out,out[1:]):
                if later["ts"]-earlier["ts"]>15 or any(
                    a<=later["ts"] and (b is None or b>=earlier["ts"]) for a,b in self.gaps):
                    continue
                later["rapid_depth_loss"] = [s for s in ("buy","sell")
                    if earlier[s]["depth"] and later[s]["depth"]*2<=earlier[s]["depth"]]
        return out

    def order(self,oid):
        observations = []
        for ts,seq,rows in self.samples():
            match = next((r for r in rows if r[0]==oid),None)
            observations.append(dict(ts=ts,sequence=seq,visible=bool(match),
                side=match[1] if match else None,price=match[2] if match else None,
                remaining=match[3] if match else None))
        result = dict(evidence="快照观察",observations=page(observations,self.offset,self.limit),
                      terminal="未知",note="仅按公开订单 ID 关联，未见不证明撤单或全部成交。")
        for field in ("maker_id","taker_id"):
            rows = [r for r in self.trades() if r[field]==oid]
            result[field] = dict(evidence="已验证事实",trades=page(rows,self.offset,self.limit),
                                 observed_size=sum((r["size"] for r in rows),D(0)),
                                 observed_value=sum((r["value"] for r in rows),D(0)))
        return result

    def samples(self):
        used = 0
        # 按交易所时间选取，不能把本地下载完成时间当作挂单时间。
        sql = """SELECT venue_time,sequence,data FROM samples WHERE product=? AND data IS NOT NULL
                 AND venue_time>=? AND venue_time<? ORDER BY venue_time LIMIT 101"""
        for i,(stamp,seq,blob) in enumerate(self.c.execute(sql,(self.p,iso(self.start),iso(int(self.end)+1)))):
            self.check()
            used += len(blob)
            if used>16*1024**2 or i>=100:
                raise BudgetError("三级快照超过 100 帧或压缩数据超过 16 MiB，请缩短范围")
            t = epoch(stamp)
            if self.start<=t<self.end:
                yield t,seq,unpack(blob)

    def research_revision(self,view):
        """按实际输入检查变化，忽略系统时钟、心跳及聚合盘口更新。"""
        digest = hashlib.sha256()
        def add(row):
            digest.update(repr(row).encode())
        add((self.p,self.threshold,view,self.limit,self.offset))
        stamps = []
        # 已完成快照只追加，只查元数据，不解压订单簿。
        for row in self.c.execute("""SELECT rowid,venue_time,sequence FROM samples
                WHERE product=? AND data IS NOT NULL AND venue_time>=? AND venue_time<?
                ORDER BY venue_time LIMIT 101""",(self.p,iso(self.start),iso(int(self.end)+1))):
            ts = epoch(row[1])
            if self.start<=ts<self.end:
                stamps.append(ts)
                add(row)
        if len(stamps)>1:
            add([gap for gap in self.gaps if gap[0]<=stamps[-1] and
                 (gap[1] is None or gap[1]>=stamps[0])])
        if stamps and self.threshold.enabled(True):
            # 只跟踪首帧之后有挂单关联的成交，覆盖迟到写入及订单关联补全。
            for n,row in enumerate(self.c.execute("""SELECT ts,id,maker_id,size FROM trades
                    WHERE product=? AND ts>=? AND ts<? AND maker_id IS NOT NULL
                    ORDER BY ts,rowid LIMIT 50001""",(self.p,iso(stamps[0]),iso(int(self.end)+1)))):
                if n>=50000:
                    raise BudgetError("超过五万笔明细，请缩短范围或使用分钟汇总")
                if stamps[0]<=epoch(row[0])<self.end:
                    add(row)
        self.check()
        return digest.hexdigest()

    def research(self):
        result = patterns(self.samples(),self.trades(),self.threshold,self.gaps)
        self.check()
        for key in ("structures","orders","candidates","disappearances"):
            result[key] = page(result[key],self.offset,self.limit)
        return result

    def agent(self):
        summary = self.order_flow()
        for key in ("raw","filtered"):
            summary[key].pop("series",None)
        try:
            frame = self.latest()
        except LookupError:
            frame = None
        result = dict(flow=summary,liquidity=None,
                      evidence=dict(type="已验证事实",trades=sorted(self.trades(),
                                    key=lambda t:t["value"],reverse=True)[:min(5,self.limit)]))
        if frame:
            result["liquidity"] = dict(ts=frame[0],**liquidity(frame[1],self.threshold,3))
        try:
            finding = self.research()
            for key in ("structures","orders","candidates","disappearances"):
                finding[key]["items"] = finding[key]["items"][:3]
            result["research"] = finding
        except BudgetError as exc:
            result["research"] = dict(evidence="未知",reason=str(exc))
        return result
