"""对指定窗口内已观察到的公开成交和聚合盘口做确定性计算。"""
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal as D, getcontext
from bisect import bisect_left

getcontext().prec = 60
BANDS = tuple(map(D, ("0.001","0.0025","0.005","0.01","0.02","0.05")))
SIDES = ("buy","sell")


@dataclass(frozen=True)
class Threshold:
    quantity: D | None = None
    notional: D | None = None
    fraction: D | None = None

    def matches(self, size, value, depth=None):
        return ((self.quantity is not None and size >= self.quantity) or
                (self.notional is not None and value >= self.notional) or
                (self.fraction is not None and depth is not None and size >= depth*self.fraction))

    def enabled(self, book=False):
        return self.quantity is not None or self.notional is not None or (book and self.fraction is not None)


def ratio(a, b):
    return a/b if b else None


def summarize(items, threshold, seconds):
    result = {}
    large = threshold.enabled()
    distribution = Counter()
    for side in SIDES:
        rows = [r for r in items if r["side"] == side]
        big = [r for r in rows if threshold.matches(r["size"],r["value"])]
        result[side] = dict(count=len(rows),size=sum((r["size"] for r in rows),D(0)),
                            value=sum((r["value"] for r in rows),D(0)),
                            large_count=len(big) if large else None,
                            large_size=sum((r["size"] for r in big),D(0)) if large else None,
                            large_value=sum((r["value"] for r in big),D(0)) if large else None)
    for r in items:
        # 按报价资产名义金额的十进制数量级分箱。
        distribution[str(r["value"].adjusted())] += 1
    buy,sell = result["buy"],result["sell"]
    total = buy["value"]+sell["value"]
    result.update(count=len(items), frequency_hz=D(len(items))/seconds,
                  cvd=buy["size"]-sell["size"], net_quote=buy["value"]-sell["value"],
                  large_value_share=ratio(buy["large_value"]+sell["large_value"],total) if large else None,
                  distribution=dict(distribution))
    return result


def flow(trades, threshold, minimum, seconds, bucket):
    def calculate(rows):
        groups = {}
        points = {}
        cvd = D(0)
        for r in rows:
            key = int(r["ts"])//bucket*bucket
            cvd += r["size"] if r["side"]=="buy" else -r["size"]
            points[key] = cvd
            if r["taker_id"]:
                g = groups.setdefault(r["taker_id"],dict(size=D(0),value=D(0),side=r["side"]))
                if g["side"] != r["side"]:
                    raise ValueError("同一主动订单方向冲突")
                g["size"] += r["size"]
                g["value"] += r["value"]
        fills = summarize(rows,threshold,seconds)
        fills["price_change"] = rows[-1]["price"]-rows[0]["price"] if len(rows)>1 else None
        moves = {s:[] for s in SIDES}
        for prev,r in zip(rows,rows[1:]):
            moves[r["side"]].append((r["price"]-prev["price"])/prev["price"])
        for s in SIDES:
            fills[s]["mean_move_vs_previous"] = ratio(sum(moves[s],D(0)),len(moves[s]))
            fills[s]["vwap"] = ratio(fills[s]["value"],fills[s]["size"])
        fills["missing_maker"] = sum(not r["maker_id"] for r in rows)
        fills["missing_taker"] = sum(not r["taker_id"] for r in rows)
        return dict(fills=fills, active_orders=summarize(list(groups.values()),threshold,seconds),
                    series=[dict(start=k,cvd=v) for k,v in points.items()])
    raw = calculate(trades)
    return dict(evidence="确定性计算",raw=raw,minimum=minimum,has_observations=bool(trades),bucket_seconds=bucket,
                filtered=calculate([r for r in trades if r["value"]>=minimum]) if minimum else raw,
                note="窗口内已观察成交。先逐笔过滤再按主动订单归并。净差额不代表外部资金流，首末价差不证明因果。")


def sorted_book(frame):
    return {s:sorted(((D(p),D(q)) for p,q in frame[s]),reverse=s=="buy") for s in SIDES}


def liquidity(book, threshold, wall_limit=10):
    bid,ask = (book[s][0][0] if book[s] else None for s in SIDES)
    mid = (bid+ask)/2 if bid and ask and bid<ask else None
    result = dict(bid=bid,ask=ask,mid=mid,spread=ask-bid if mid else None,
                  relative_spread=(ask-bid)/mid if mid else None, evidence="确定性计算")
    for side in SIDES:
        total = sum((q for p,q in book[side]),D(0))
        walls = []
        bands = [D(0)]*len(BANDS)
        for p,q in book[side]:
            if mid:
                i = bisect_left(BANDS,abs(p-mid)/mid)
                if i<len(bands):
                    bands[i] += q
            if threshold.matches(q,p*q,total):
                walls.append(dict(price=p,size=q,value=p*q))
        for i in range(1,len(bands)):
            bands[i] += bands[i-1]
        result[side] = dict(depth=total,bands=dict(zip(map(str,BANDS),bands)) if mid else None,
                            wall_count=len(walls) if threshold.enabled(True) else None,
                            walls=sorted(walls,key=lambda w:w["size"],reverse=True)[:wall_limit])
    b,a = (result[s]["depth"] for s in SIDES)
    result["imbalance"] = ratio(b-a,b+a)
    return result


def simulate(book,side,amount,unit):
    """买入消耗卖盘，卖出消耗买盘。报价金额模式允许吃掉部分档位。"""
    if side not in SIDES or unit not in ("base","quote") or amount<=0:
        raise ValueError("模拟参数非法")
    other = "sell" if side=="buy" else "buy"
    levels = book[other]
    remaining = amount
    size = value = D(0)
    worst = None
    used = 0
    for price,available in levels:
        taken = min(remaining,available if unit=="base" else price*available)
        size += taken if unit=="base" else taken/price
        value += taken*price if unit=="base" else taken
        remaining -= taken
        used += 1
        worst = price
        if not remaining:
            break
    average = ratio(value,size)
    impact = abs(average-levels[0][0])/levels[0][0] if average else None
    return dict(evidence="确定性计算",side=side,unit=unit,requested=amount,remaining=remaining,
                sufficient=not remaining,average_price=average,filled_base=size,filled_quote=value,
                levels_used=used,worst_price=worst,impact_vs_best=impact,
                depth_share=ratio(size,sum((q for _,q in levels),D(0))),
                disclaimer="仅模拟这一帧的可见深度，不含其他场所流动性和费用，不保证实际成交。")
