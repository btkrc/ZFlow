"""单个交易对的订单簿。异常时由上层废弃整本并重新同步。"""
from dataclasses import replace
from .models import Order, positive


class Book:
    def __init__(self, snapshot):
        self.product = snapshot.product
        self.sequence = self.base = snapshot.sequence
        self.orders = snapshot.orders.copy()

    def apply(self, e):
        if self.product != e.product:
            raise ValueError("交易对错配")
        if e.kind == "heartbeat":
            if e.sequence > self.sequence:
                raise ValueError("心跳序列领先")
            return "心跳"
        if e.kind == "activate" and e.sequence is None:
            return "止损激活通知"
        if e.sequence <= self.base:
            return "快照已包含"
        if e.sequence == self.sequence:
            return "重复"
        if e.sequence != self.sequence + 1:
            raise ValueError(f"序列中断或乱序 {self.sequence} -> {e.sequence}")
        result = self._update(e)
        self.sequence = e.sequence
        return result

    def _update(self, e):
        if e.kind in ("received", "activate"):
            return "未入簿"
        if not e.order_id or e.side not in ("buy", "sell"):
            raise ValueError("订单标识或方向异常")
        old = self.orders.get(e.order_id)
        if e.kind == "open":
            if old:
                raise ValueError("重复入簿")
            self.orders[e.order_id] = Order(e.order_id, e.side, positive(e.price), positive(e.size))
            return "挂单"
        if e.kind not in ("match", "done", "change"):
            raise ValueError("未知事件")
        if not old:
            if e.kind == "match":
                raise ValueError("未找到挂单方")
            return "未在簿"
        if old.side != e.side or (e.old_price is not None and old.price != e.old_price):
            raise ValueError("原订单不一致")
        if e.kind == "done":
            if e.reason != "canceled" or e.size != old.size or e.price != old.price:
                raise ValueError("结束状态与剩余量不符")
            del self.orders[old.id]
            return "撤单"
        if e.kind == "change":
            if e.old_size != old.size or (e.old_price is None and e.price != old.price):
                raise ValueError("变更前订单不符")
            self.orders[old.id] = replace(old, price=positive(e.price), size=positive(e.size))
            return "变更"
        if e.price != old.price or positive(e.size) > old.size:
            raise ValueError("成交与挂单不符")
        if e.size == old.size:
            del self.orders[old.id]
            return "完全成交"
        self.orders[old.id] = replace(old, size=old.size - e.size)
        return "部分成交"

    def depth(self):
        levels = {"buy": {}, "sell": {}}
        for o in self.orders.values():
            side = levels[o.side]
            side[o.price] = side.get(o.price, 0) + o.size
        return {side: [[str(p), str(q)] for p, q in sorted(rows.items(), reverse=side == "buy")]
                for side, rows in levels.items()}


class AggregatedBook:
    """聚合档位与逐订单快照独立，变动只表示可见数量差。"""

    def __init__(self, product):
        self.product = product
        self.ready = False
        self.levels = {"buy": {}, "sell": {}}

    def apply(self, e):
        if e.product != self.product:
            raise ValueError("交易对错配")
        if e.kind not in ("snapshot", "l2update"):
            return 0
        initial = e.kind == "snapshot"
        if initial:
            self.levels = {"buy": {}, "sell": {}}
        elif not self.ready:
            raise ValueError("尚未收到聚合快照")
        largest = 0
        for side, price, size in e.levels:
            if not size.is_finite() or size < 0:
                raise ValueError("数量非法")
            rows = self.levels[side]
            if not initial:
                largest = max(largest, price * abs(size - rows.get(price, 0)))
            if size:
                rows[price] = size
            else:
                rows.pop(price, None)
        if sum(map(len, self.levels.values())) > 200000:
            raise ValueError("盘口超出档位预算")
        self.ready = True
        return largest

    def depth(self):
        return {s: [[str(p), str(q)] for p, q in rows.items()]
                for s, rows in self.levels.items()}
