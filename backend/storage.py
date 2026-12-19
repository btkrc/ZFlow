"""本地单交易所数据库，持久化原始消息及独立的成交和深度序列。"""
import json
from decimal import Decimal
import sqlite3
import time
import zlib
from contextlib import contextmanager

from .coinbase import validate


class Store:
    def __init__(self, path, default, limit):
        self.path, self.limit = path, limit
        with self.db() as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript("""
                CREATE TABLE IF NOT EXISTS gaps(product TEXT, start REAL, reason TEXT,
                    recovered REAL, sequence INTEGER);
                CREATE UNIQUE INDEX IF NOT EXISTS pending ON gaps(product) WHERE recovered IS NULL;
                CREATE TABLE IF NOT EXISTS events(product TEXT, ts REAL, sequence INTEGER,
                    kind TEXT, result TEXT, raw BLOB);
                CREATE INDEX IF NOT EXISTS history ON events(product,ts);
                CREATE TABLE IF NOT EXISTS trades(product TEXT, id TEXT, ts TEXT, maker TEXT,
                    taker TEXT, price TEXT, size TEXT, PRIMARY KEY(product,id));
                CREATE TABLE IF NOT EXISTS depth(product TEXT, ts REAL, sequence INTEGER, levels BLOB);
                CREATE INDEX IF NOT EXISTS frames ON depth(product,ts);
                CREATE TABLE IF NOT EXISTS sync(product TEXT, ts REAL, sequence INTEGER, orders BLOB);
                CREATE TABLE IF NOT EXISTS cursor(product TEXT PRIMARY KEY, high INTEGER);
                CREATE TABLE IF NOT EXISTS holes(product TEXT, lo INTEGER, hi INTEGER,
                    detected REAL, resolved REAL);
                CREATE INDEX IF NOT EXISTS pending_ids ON holes(product,hi) WHERE resolved IS NULL;
                CREATE TABLE IF NOT EXISTS samples(product TEXT, started REAL, reason TEXT,
                    status TEXT, venue_time TEXT, finished REAL, sequence INTEGER, data BLOB);
                CREATE INDEX IF NOT EXISTS budget ON samples(started);
                CREATE INDEX IF NOT EXISTS sample_venue ON samples(product,venue_time) WHERE data IS NOT NULL;
                CREATE INDEX IF NOT EXISTS sample_start ON samples(product,started);
                CREATE INDEX IF NOT EXISTS gap_start ON gaps(product,start);
                CREATE TABLE IF NOT EXISTS usage(product TEXT, ts REAL, seconds REAL, messages INTEGER,
                    ws_bytes INTEGER, compressed_bytes INTEGER, levels INTEGER, queue_peak INTEGER,
                    processing_cpu REAL);
                CREATE INDEX IF NOT EXISTS recent_usage ON usage(product,ts);
                CREATE TABLE IF NOT EXISTS throttle(id INTEGER PRIMARY KEY, until REAL);
                CREATE TABLE IF NOT EXISTS checkpoint(product TEXT PRIMARY KEY, ts REAL);
            """)
            c.execute("BEGIN IMMEDIATE")
            # 仅在首次建表时初始化，已有空表也代表用户的选择。
            if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='monitors'").fetchone():
                products = dict.fromkeys(validate(p.strip()) for p in default.split(",") if p.strip())
                if len(products)>limit:
                    raise ValueError("初始监控数量超过 ZFLOW_LIMIT")
                c.execute("CREATE TABLE monitors(product TEXT PRIMARY KEY, state TEXT)")
                c.executemany("INSERT INTO monitors VALUES (?, 'active')", ((p,) for p in products))
            columns = {row[1] for row in c.execute("PRAGMA table_info(trades)")}
            if "source" not in columns:
                c.execute("ALTER TABLE trades ADD COLUMN maker_id TEXT")
                c.execute("ALTER TABLE trades ADD COLUMN taker_id TEXT")
                c.execute("ALTER TABLE trades ADD COLUMN source TEXT DEFAULT 'unknown'")
                c.execute("ALTER TABLE trades ADD COLUMN missing_link INTEGER DEFAULT 1")
            c.execute("CREATE INDEX IF NOT EXISTS trade_time ON trades(product,ts)")

    @contextmanager
    def db(self):
        c = sqlite3.connect(self.path, timeout=5)
        try:
            with c:
                yield c
        finally:
            c.close()

    def monitors(self):
        with self.db() as c:
            return dict(c.execute("SELECT * FROM monitors WHERE state != 'removed'"))

    def change(self, product, action):
        with self.db() as c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute("SELECT state FROM monitors WHERE product=?", (product,)).fetchone()
            state = row[0] if row else "removed"
            if action == "add" and state == "removed" or action == "resume" and state == "paused":
                if c.execute("SELECT count(*) FROM monitors WHERE state='active'").fetchone()[0] >= self.limit:
                    raise ValueError("监控数量达到上限")
                target = "active"
            elif action == "pause" and state == "active":
                target = "paused"
            elif action == "remove" and state != "removed":
                target = "removed"
            else:
                raise ValueError("无效的监控状态变更")
            c.execute("INSERT OR REPLACE INTO monitors VALUES (?,?)", (product, target))

    def gap(self, product, reason):
        with self.db() as c:
            last = c.execute("SELECT ts FROM checkpoint WHERE product=?", (product,)).fetchone()
            c.execute("""INSERT INTO gaps VALUES (?,?,?,NULL,NULL)
                ON CONFLICT(product) WHERE recovered IS NULL DO NOTHING""",
                      (product, last[0] if last else time.time(), reason))

    def recover_start(self, product):
        with self.db() as c:
            c.execute("BEGIN IMMEDIATE")
            c.execute("""UPDATE samples SET status='服务中断，采样结果未知',finished=?
                         WHERE product=? AND status='请求中' AND finished IS NULL""",(time.time(),product))
            row = c.execute("SELECT ts FROM checkpoint WHERE product=?", (product,)).fetchone()
            if row:
                c.execute("INSERT OR IGNORE INTO gaps VALUES (?,?,?,NULL,NULL)",
                          (product, row[0], "服务中断",))

    @staticmethod
    def record_trade(c, t, source):
        c.execute("""INSERT INTO trades VALUES (?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(product,id) DO UPDATE SET maker_id=excluded.maker_id,
            taker_id=excluded.taker_id, source=excluded.source, missing_link=0
            WHERE trades.missing_link=1 AND excluded.missing_link=0""",
                  (t.product, t.id, t.time, t.maker, t.taker, str(t.price), str(t.size),
                   t.maker_id, t.taker_id, source, int(not (t.maker_id and t.taker_id))))

    @staticmethod
    def observe(c, p, n, actual, now):
        """心跳仅报告上界，成交才允许填补缺号。"""
        row = c.execute("SELECT high FROM cursor WHERE product=?", (p,)).fetchone()
        if not row and not actual:
            return
        if not row or n > row[0]:
            if row and row[0]+1 <= n-int(actual):
                c.execute("INSERT INTO holes VALUES (?,?,?,?,NULL)",
                          (p, row[0]+1, n-int(actual), now))
            c.execute("INSERT OR REPLACE INTO cursor VALUES (?,?)", (p, n))
        elif actual:
            hole = c.execute("""SELECT rowid,lo,hi,detected FROM holes
                WHERE product=? AND resolved IS NULL AND lo<=? AND hi>=?""", (p,n,n)).fetchone()
            if hole:
                key, lo, hi, detected = hole
                c.execute("UPDATE holes SET lo=?, hi=?, resolved=? WHERE rowid=?", (n,n,now,key))
                for a,b in ((lo,n-1),(n+1,hi)):
                    if a <= b:
                        c.execute("INSERT INTO holes VALUES (?,?,?,?,NULL)", (p,a,b,detected))

    def save(self, product, rows, frame=None):
        # 先压缩有界批次，再取得写锁，避免大快照压缩阻塞其他市场和分钟汇总。
        if any(e.product != product for _,e in rows):
            raise ValueError("交易对不符")
        payloads = [zlib.compress(e.raw.encode(),1) for _,e in rows]
        blob = pack(frame) if frame is not None else None
        total = sum(map(len,payloads))
        with self.db() as c:
            c.execute("BEGIN IMMEDIATE")
            for (ts,e),raw in zip(rows,payloads):
                label = "已验证事实" if e.trade else "快照观察" if e.kind == "snapshot" else "公开消息"
                c.execute("INSERT INTO events VALUES (?,?,?,?,?,?)",
                          (product,ts,e.sequence,e.kind,label,raw))
                if e.trade:
                    self.record_trade(c,e.trade,"ws")
                    self.observe(c,product,int(e.trade.id),True,ts)
                elif e.last_id is not None:
                    self.observe(c,product,e.last_id,False,ts)
                elif e.kind == "snapshot":
                    c.execute("UPDATE gaps SET recovered=? WHERE product=? AND recovered IS NULL",
                              (ts, product))
            if blob is not None:
                total += len(blob)
                c.execute("INSERT INTO depth VALUES (?,?,NULL,?)", (product,rows[-1][0],blob))
            c.execute("INSERT OR REPLACE INTO checkpoint VALUES (?,?)", (product,rows[-1][0]))
        return total

    def missing(self, p):
        with self.db() as c:
            return c.execute("""SELECT lo,hi FROM holes WHERE product=? AND resolved IS NULL
                AND detected<? ORDER BY hi DESC LIMIT 1""", (p,time.time()-2)).fetchone()

    def repair(self, p, trades):
        count = 0
        with self.db() as c:
            c.execute("BEGIN IMMEDIATE")
            for t in sorted(trades,key=lambda x:int(x.id),reverse=True):
                n = int(t.id)
                if t.product == p and c.execute("""SELECT 1 FROM holes WHERE product=?
                    AND resolved IS NULL AND lo<=? AND hi>=?""", (p,n,n)).fetchone():
                    self.record_trade(c,t,"rest")
                    self.observe(c,p,n,True,time.time())
                    count += 1
        return count

    def reserve(self, p, reason, interval, cooldown, budget, now):
        """在请求前原子扣减全局滚动预算，跨进程重启保留。"""
        with self.db() as c:
            c.execute("BEGIN IMMEDIATE")
            if c.execute("SELECT 1 FROM throttle WHERE until>?", (now,)).fetchone():
                return
            last = c.execute("SELECT max(started) FROM samples WHERE product=?", (p,)).fetchone()[0]
            if last is not None and now-last < (interval if reason=="定时" else cooldown):
                return
            count, latest = c.execute("SELECT count(*),max(started) FROM samples WHERE started>?",
                                      (now-3600,)).fetchone()
            if count >= budget or latest is not None and now-latest < 30:
                return
            return c.execute("INSERT INTO samples(product,started,reason,status) VALUES (?,?,?,?)",
                             (p,now,reason,"请求中")).lastrowid

    def finish(self, key, snapshot=None, error=None):
        data = None
        if snapshot:
            data = pack([[o.id,o.side,str(o.price),str(o.size)] for o in snapshot.orders.values()])
        with self.db() as c:
            c.execute("""UPDATE samples SET status=?,venue_time=?,finished=?,sequence=?,data=?
                          WHERE rowid=?""", (error or "快照观察",snapshot and snapshot.time,
                          time.time(),snapshot and snapshot.sequence,data,key))
        return len(data or b"")

    def rate_limit(self, seconds):
        with self.db() as c:
            c.execute("INSERT OR REPLACE INTO throttle VALUES (1,?)", (time.time()+seconds,))

    def blocked(self):
        with self.db() as c:
            return bool(c.execute("SELECT 1 FROM throttle WHERE until>?",(time.time(),)).fetchone())

    def stats(self, p, limit):
        """按最近 N 笔已观察成交统计，缺少对应 ID 的成交不参与归并。"""
        with self.db() as c:
            rows = c.execute("""SELECT id,maker_id,taker_id,taker,price,size,missing_link
                FROM trades WHERE product=? ORDER BY ts DESC,rowid DESC LIMIT ?""",(p,limit)).fetchall()
        result = {"证据":"确定性计算","交易对":p,"最近成交上限":limit,"关联缺失":sum(r[6] for r in rows)}
        for i,name in enumerate(("逐笔","挂单","主动订单")):
            groups = {}
            for row in rows:
                if not row[i]:
                    continue
                g = groups.setdefault(row[i], [0,Decimal(0),Decimal(0),row[3] if i!=1 else
                                               {"buy":"sell","sell":"buy"}[row[3]]])
                g[0] += 1
                g[1] += Decimal(row[5])
                g[2] += Decimal(row[4])*Decimal(row[5])
            result[name] = {"组数":len(groups),
                            "成交量":sum(g[1] for g in groups.values()),
                            "成交额":sum(g[2] for g in groups.values()),
                            "明细":{key:dict(成交笔数=g[0],成交量=g[1],成交额=g[2],方向=g[3])
                                    for key,g in groups.items()}}
        return result



    def status(self,p):
        """最近一小时实际压缩载荷，不按比例分摊共享页或进程开销。"""
        since = time.time()-3600
        with self.db() as c:
            sec,n,ws,stored,levels,peak,cpu = c.execute("""SELECT sum(seconds),sum(messages),
                sum(ws_bytes),sum(compressed_bytes),max(levels),max(queue_peak),sum(processing_cpu)
                FROM usage WHERE product=? AND ts>=?""",(p,since)).fetchone()
            size = c.execute("""SELECT coalesce(sum(length(data)),0) FROM samples
                WHERE product=? AND finished>=?""",(p,since)).fetchone()[0]
            missing = c.execute("""SELECT coalesce(sum(hi-lo+1),0) FROM holes
                WHERE product=? AND resolved IS NULL""",(p,)).fetchone()[0]
            latest = c.execute("""SELECT started,status FROM samples WHERE product=?
                ORDER BY started DESC LIMIT 1""",(p,)).fetchone()
            gap = c.execute("""SELECT start,reason,recovered FROM gaps WHERE product=?
                ORDER BY start DESC LIMIT 1""",(p,)).fetchone()
        return dict(交易对=p,采集秒数=sec,消息=n,输入字节=ws,盘口消息与深度压缩字节=stored,
                    三级快照压缩字节=size,压缩载荷每秒字节=((stored or 0)+size)/sec if sec else None,
                    档位峰值=levels,队列峰值=peak,盘口处理CPU秒=cpu,待补成交数=missing,
                    最近三级采样=latest,最近中断=gap)

    def usage(self, metrics):
        with self.db() as c:
            c.execute("INSERT INTO usage VALUES (?,?,?,?,?,?,?,?,?)", metrics)


def pack(obj):
    return zlib.compress(json.dumps(obj, separators=(",", ":")).encode(), 1)
