"""基于独立 L3 观察与已关联成交的候选规则，不推断账户身份。"""
from collections import defaultdict
from decimal import Decimal as D
from heapq import nsmallest

from .analytics import SIDES, ratio

TOL = D("0.05")
NEAR = D("0.0025")


def direction(delta):
    return "上移" if delta>0 else "下移" if delta<0 else "不变"


def near(a,b):
    return abs(a-b)<=max(a,b)*TOL


def symmetry(orders, mid):
    """每侧最近 64 单，按候选中心聚类。同一结构每档只选一对。"""
    if mid is None:
        return
    bids, asks = (nsmallest(64,(o for o in orders.values() if o["side"]==s),
                            key=lambda o:(abs(o["price"]-mid),-o["size"],o["id"])) for s in SIDES)
    centers = defaultdict(dict)
    for b in bids:
        for a in asks:
            pb,pa = b["price"],a["price"]
            center = (pb+pa)/2
            if abs(center-mid)>mid*D("0.005"):
                continue
            r = b["size"]/a["size"]
            multiple = max(r,1/r)
            if not any(near(multiple,D(i)) for i in (1,2,3,4)):
                continue
            d = center-pb
            centers[center].setdefault(d,dict(bid_id=b["id"],ask_id=a["id"],
                bid_size=b["size"],ask_size=a["size"],distance=d,quantity_ratio=r,
                value_ratio=r*pb/pa,similar_value=near(b["size"]*pb,a["size"]*pa)))
    if not centers:
        return
    center = max(centers,key=lambda k:(len(centers[k]),-abs(k-mid)))
    layers = [centers[center][d] for d in sorted(centers[center])]
    for layer in layers:
        layer["distance_ratio"] = layer["distance"]/layers[0]["distance"]
        layer["bid_quantity_ratio"] = layer["bid_size"]/layers[0]["bid_size"]
        layer["ask_quantity_ratio"] = layer["ask_size"]/layers[0]["ask_size"]
    return dict(center=center,layers=layers,multilevel=len(layers)>=2,
                basis="共同中心，数量比接近 1 至 4 倍或其倒数，容差 5%，每侧最近 64 单中优先层数最多的结构")


def similar_structure(a,b):
    if not a or not b or len(a["layers"])!=len(b["layers"]):
        return False
    return all(near(x[k],y[k]) for x,y in zip(a["layers"],b["layers"])
               for k in ("distance","bid_size","ask_size"))


def patterns(samples,trades,threshold,gaps,max_interval=3600):
    fills = defaultdict(list)
    for t in trades:
        if t["maker_id"]:
            fills[t["maker_id"]].append(t)
    tracked = {}
    structures,signals,losses = [],[],[]
    prior = {}
    prior_time = None
    previous_structure = None
    count = transitions = 0
    for ts,sequence,rows in samples:
        count += 1
        current = {}
        depth = dict.fromkeys(SIDES,D(0))
        best = dict.fromkeys(SIDES)
        for oid,side,price,size in rows:
            p,q = D(price),D(size)
            current[oid] = dict(id=oid,side=side,price=p,size=q)
            depth[side] += q
            choose = max if side=="buy" else min
            best[side] = choose(best[side] or p,p)
        mid = (best["buy"]+best["sell"])/2 if all(best.values()) and best["buy"]<best["sell"] else None
        linked = (prior_time is not None and 0<ts-prior_time<=max_interval and
                  not any(start<=ts and (end is None or end>=prior_time) for start,end in gaps))
        structure = symmetry(current,mid)
        if structure:
            same = linked and similar_structure(previous_structure,structure)
            first = previous_structure["first_seen"] if same else ts
            structure.update(time=ts,sequence=sequence,first_seen=first,observed_span=ts-first,
                             movement=direction(structure["center"]-previous_structure["center"]) if same else None,
                             evidence="算法推断")
            structures.append(structure)
        previous_structure = structure
        for oid,order in current.items():
            p,q,side = order["price"],order["size"],order["side"]
            if oid not in tracked:
                if not threshold.matches(q,p*q,depth[side]):
                    continue
                tracked[oid] = dict(id=oid,side=side,first_seen=ts,initial_observed=q,
                                    observations=0,evidence="快照观察",cancelled=None,terminal="未知")
                if len(tracked)>10000:
                    raise ValueError("大单超过一万，请提高阈值或缩短窗口")
            item = tracked[oid]
            item.update(last_seen=ts,last_price=p,last_size=q,observations=item["observations"]+1,
                        last_sequence=sequence,mid_distance=(p-mid)/mid if mid else None,
                        observed_span=ts-item["first_seen"])
        if linked:
            transitions += 1
            new = [o for k,o in current.items() if k not in prior]
            eligible = [o for k,o in prior.items() if k in tracked]
            if len(new)*len(eligible)>1000000:
                raise ValueError("候选比较过多，请提高阈值或缩短窗口")
            for old in eligible:
                oid,side,p,q = old["id"],old["side"],old["price"],old["size"]
                hits = [t for t in fills[oid] if prior_time<t["ts"]<=ts]
                filled = sum((t["size"] for t in hits),D(0))
                missing = oid not in current
                evidence = dict(old_id=oid,side=side,from_time=prior_time,to_time=ts,
                                interval=ts-prior_time,old_price=p,old_size=q,observed_fill=filled,
                                fill_count=len(hits),trade_ids=[t["id"] for t in hits[:5]])
                if missing:
                    losses.append(dict(**evidence,evidence="快照观察",reason="未知",
                                       visible_notional=p*q))
                    if filled<q:
                        signals.append(dict(**evidence,type="疑似撤单",evidence="算法推断",
                                            basis="相邻有效采样不再可见，关联成交不足以解释全部数量",
                                            visible_notional=p*q))
                if not (filled or missing):
                    continue
                choices = [o for o in new if o["side"]==side and near(o["size"],q)
                           and ((filled and abs(o["price"]-p)<=p*NEAR)
                                or (missing and filled<q and o["price"]!=p))]
                if choices:
                    o = min(choices,key=lambda x:(abs(x["price"]-p),abs(x["size"]-q),x["id"]))
                    delta = o["price"]-p
                    refill = filled and abs(delta)<=p*NEAR
                    signals.append(dict(**evidence,type="疑似补单" if refill else "疑似迁移",
                        evidence="算法推断",new_id=o["id"],new_size=o["size"],new_price=o["price"],
                        movement=direction(delta),price_delta=delta,size_delta=o["size"]-q,
                        after_last_fill=ts-hits[-1]["ts"] if hits else None,
                        basis="同侧新 ID，数量相近且观察到成交，价格距离不超过 0.25%" if refill
                              else "旧单不再可见，异价同侧出现相近数量的新 ID"))
                if len(signals)>10000:
                    raise ValueError("候选超过上限，请缩短窗口")
        prior,prior_time = current,ts
    for oid,item in tracked.items():
        observed = [r for r in fills[oid] if r["ts"]>=item["first_seen"]]
        total = sum((t["size"] for t in observed),D(0))
        item.update(visible_at_last_sample=oid in prior,observed_fill=total,
                    fill_ratio=ratio(total,item["initial_observed"]),fill_count=len(observed))
    summary = {}
    for side in SIDES:
        selected = [x for x in signals if x["side"]==side]
        cancel = [x for x in selected if x["type"]=="疑似撤单"]
        refill = [x for x in selected if x["type"]=="疑似补单"]
        summary[side] = dict(cancel_candidates=len(cancel),
                             cancel_visible_value=sum(x["visible_notional"] for x in cancel),
                             migrations=sum(x["type"]=="疑似迁移" for x in selected),
                             replenishments=len(refill),replenished_size=sum(x["new_size"] for x in refill),
                             observed_fill=sum(x["observed_fill"] for x in refill))
    return dict(samples=count,comparable_intervals=transitions,orders=list(tracked.values()),
                structures=structures,candidates=signals,disappearances=losses,
                candidate_summary=summary if transitions and threshold.enabled(True) else None,
                limitation="相邻快照只证明时点状态。候选可能重叠，不证明撤单、因果关系、同一账户或操纵；观察跨度不代表连续存在。")
