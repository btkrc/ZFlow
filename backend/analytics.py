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


def summarize(items, threshold, seconds, *, fills=False):
    """逐笔累加，终端汇总可直接消费游标，不保留整个窗口。"""
    large = threshold.enabled()
    result = {s:dict(count=0,size=D(0),value=D(0),large_count=0 if large else None,
                     large_size=D(0) if large else None,large_value=D(0) if large else None)
              for s in SIDES}
    distribution = Counter()
    moves = {s:D(0) for s in SIDES}
    steps = Counter()
    first = previous = None
    missing_maker = missing_taker = 0
    for r in items:
        side = r["side"]
        total = result[side]
        total["count"] += 1
        total["size"] += r["size"]
        total["value"] += r["value"]
        if large and threshold.matches(r["size"],r["value"]):
            total["large_count"] += 1
            total["large_size"] += r["size"]
            total["large_value"] += r["value"]
        distribution[str(r["value"].adjusted())] += 1
        if fills:
            if previous is None:
                first = r["price"]
            else:
                moves[side] += (r["price"]-previous)/previous
                steps[side] += 1
            previous = r["price"]
            missing_maker += not r["maker_id"]
            missing_taker += not r["taker_id"]
    buy,sell = result["buy"],result["sell"]
    count = buy["count"]+sell["count"]
    result.update(count=count,frequency_hz=D(count)/seconds,
                  cvd=buy["size"]-sell["size"],net_quote=buy["value"]-sell["value"],
                  large_value_share=ratio(buy["large_value"]+sell["large_value"],buy["value"]+sell["value"]) if large else None,
                  distribution=dict(distribution))
    if fills:
        result.update(price_change=previous-first if count>1 else None,
                      missing_maker=missing_maker,missing_taker=missing_taker)
        for side in SIDES:
            total = result[side]
            total.update(mean_move_vs_previous=ratio(moves[side],steps[side]),vwap=ratio(total["value"],total["size"]))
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
        fills = summarize(rows,threshold,seconds,fills=True)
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
