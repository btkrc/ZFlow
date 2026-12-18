"""第一阶段成交只追加，补偿写入也取得新 rowid；已写记录只可能补全关联字段。"""
import argparse
from decimal import Decimal as D, getcontext
import os
from pathlib import Path
import sqlite3
import time

from .queries import epoch, iso, BudgetError, page


def add(totals, minute, side, count, size, value):
    i = {"buy":0,"sell":3}[side]
    values = totals.setdefault(minute,[0,D(0),D(0),0,D(0),D(0)])
    values[i] += count
    values[i+1] += size
    values[i+2] += value


def refresh(c):
    """按新增行分批更新，先读出再短事务写，避免长时间占用采集写锁。"""
    getcontext().prec = 60
    c.execute("""CREATE TABLE IF NOT EXISTS zflow_minute(
        product TEXT,minute INTEGER,side TEXT,n INTEGER,qty TEXT,value TEXT,
        PRIMARY KEY(product,minute,side))""")
    c.execute("CREATE TABLE IF NOT EXISTS zflow_progress(id INTEGER PRIMARY KEY, high INTEGER)")
    c.execute("INSERT OR IGNORE INTO zflow_progress VALUES(1,0)")
    c.commit()
    high = c.execute("SELECT high FROM zflow_progress WHERE id=1").fetchone()[0]
    batch = c.execute("""SELECT rowid,product,ts,taker,size,price FROM trades
                          WHERE rowid>? ORDER BY rowid LIMIT 5000""",(high,)).fetchall()
    if not batch:
        return 0
    grouped = {}
    for _,product,ts,side,size,price in batch:
        key = product,int(epoch(ts))//60*60,side
        g = grouped.setdefault(key,[0,D(0),D(0)])
        g[0] += 1
        g[1] += D(size)
        g[2] += D(size)*D(price)
    with c:
        changed = c.execute("UPDATE zflow_progress SET high=? WHERE id=1 AND high=?",
                            (batch[-1][0],high)).rowcount
        if changed!=1:
            raise RuntimeError("检测到并发汇总，请只运行一个实例")
        for key,(n,q,v) in grouped.items():
            old = c.execute("""SELECT n,qty,value FROM zflow_minute
                            WHERE product=? AND minute=? AND side=?""",key).fetchone()
            if old:
                n += old[0]
                q += D(old[1])
                v += D(old[2])
            c.execute("INSERT OR REPLACE INTO zflow_minute VALUES(?,?,?,?,?,?)",
                      (*key,n,str(q),str(v)))
    return len(batch)


def summary(w):
    """合并完整分钟、未汇总尾部和时间边界上的逐笔记录。"""
    c = w.c
    step = w.bucket
    totals = {}
    available = c.execute("SELECT 1 FROM sqlite_master WHERE name='zflow_progress'").fetchone()
    high = 0
    first = (int(w.start)//60+int(w.start%60!=0))*60
    last = int(w.end)//60*60
    if available and first<last:
        high = c.execute("SELECT high FROM zflow_progress WHERE id=1").fetchone()[0]
        for minute,side,n,q,v in c.execute("""SELECT minute,side,n,qty,value FROM zflow_minute
            WHERE product=? AND minute>=? AND minute<?""",(w.p,first,last)):
            add(totals,minute//step*step,side,n,D(q),D(v))
    if high:
        parts = [(w.start,first,0,high),(last,w.end,0,high),(w.start,w.end,high,2**63-1)]
    else:
        parts = [(w.start,w.end,0,2**63-1)]
    for start,end,lo,hi in parts:
        if start>=end:
            continue
        # 只在未汇总尾部使用 rowid 索引，边界分钟走已有的交易对时间索引。
        table = "trades NOT INDEXED" if lo else "trades INDEXED BY trade_time"
        rows = c.execute(f"""SELECT ts,taker,size,price FROM {table} WHERE product=?
                    AND rowid>? AND rowid<=? AND ts>=? AND ts<? LIMIT 50001""",
                    (w.p,lo,hi,iso(start),iso(int(end)+1)))
        for i,(stamp,side,q,p) in enumerate(rows):
            if i>=50000:
                raise BudgetError("未汇总成交过多，请运行 python -m backend.rollup 或缩短窗口")
            ts = epoch(stamp)
            if start<=ts<end:
                add(totals,int(ts)//step*step,side,1,D(q),D(q)*D(p))
    points = []
    cvd = net = D(0)
    count = 0
    buy = sell = buy_value = sell_value = D(0)
    for minute,(n,b,v,m,s,u) in sorted(totals.items()):
        count += n+m
        buy += b
        sell += s
        buy_value += v
        sell_value += u
        cvd += b-s
        net += v-u
        points.append(dict(start=minute,count=n+m,buy_size=b,sell_size=s,buy_value=v,sell_value=u,cvd=cvd))
    return dict(evidence="确定性计算",count=count,buy_size=buy,sell_size=sell,buy_value=buy_value,
                sell_value=sell_value,cvd=cvd,net_quote=net,series=page(points,w.offset,w.limit),
                note="仅未过滤的已观察逐笔成交。空白区间不插值，净差额不代表外部资金流。")


def main():
    parser = argparse.ArgumentParser(description="增量构建分钟汇总")
    parser.add_argument("--watch",action="store_true")
    args = parser.parse_args()
    path = Path(os.getenv("ZFLOW_DB","data/local.sqlite")).resolve()
    with sqlite3.connect(path.as_uri()+"?mode=rw",uri=True,timeout=3) as c:
        while True:
            n = refresh(c)
            if n<5000:
                if not args.watch:
                    break
                time.sleep(5)


if __name__=="__main__":
    main()
