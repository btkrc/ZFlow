"""仅访问 Coinbase Exchange 公开接口。"""
import asyncio
import json
import re
import time
from decimal import Decimal
from urllib.request import Request, urlopen

from websockets.asyncio.client import connect

from .models import (Exchange, Product, Order, OrderEvent, Trade,
                     MarketStatistics, OrderBookSnapshot, positive)


def validate(product):
    if not re.fullmatch(r"[A-Z0-9.]{1,32}-[A-Z0-9.]{1,32}", product):
        raise ValueError("交易对格式错误")
    return product


def trade(product, d):
    side = d["side"]
    return Trade(product, str(d["trade_id"]), d["time"], side,
                 {"buy": "sell", "sell": "buy"}[side],
                 positive(d["price"]), positive(d["size"]),
                 d.get("maker_order_id") or None, d.get("taker_order_id") or None)


def event(product, raw):
    d = json.loads(raw, parse_float=Decimal)
    kind = d["type"]
    if kind == "error":
        raise ConnectionError(d.get("reason") or d["message"])
    if kind == "subscriptions":
        names = {c["name"] for c in d["channels"] if product in c["product_ids"]}
        if not {"matches", "heartbeat"} <= names or not names & {"level2_50", "level2_batch"}:
            raise ConnectionError("未确认完整订阅")
        return OrderEvent(product, None, kind, raw)
    if product != d["product_id"]:
        raise ValueError("交易对错配")
    seq = d.get("sequence")
    if kind in ("match", "last_match"):
        return OrderEvent(product, seq, kind, raw, trade=trade(product, d))
    if kind == "heartbeat":
        return OrderEvent(product, seq, kind, raw, last_id=int(d["last_trade_id"]))
    if kind == "snapshot":
        levels = tuple((side, positive(p), positive(q))
                       for key, side in (("bids", "buy"), ("asks", "sell"))
                       for p, q in d[key])
    elif kind == "l2update":
        levels = tuple((side, positive(p), Decimal(q)) for side, p, q in d["changes"])
    else:
        raise ValueError(f"未知消息 {kind}")
    return OrderEvent(product, None, kind, raw, levels=levels)


class Coinbase:
    exchange = Exchange("coinbase")

    def get(self, path):
        req = Request("https://api.exchange.coinbase.com/products" + path,
                      headers={"User-Agent": "ZFlow/0.1", "Accept": "application/json"})
        limit = 32 * 1024**2
        deadline = time.monotonic()+40
        body = bytearray()
        with urlopen(req, timeout=12) as response:
            while len(body)<=limit:
                if time.monotonic()>deadline:
                    raise TimeoutError("REST 总耗时超限")
                chunk = response.read1(65536)
                if not chunk:
                    break
                body.extend(chunk)
            expected = response.headers.get("Content-Length")
            if expected and len(body)!=int(expected):
                raise ValueError("REST 响应长度不符")
        if len(body) > limit:
            raise ValueError("响应超过内存预算")
        return json.loads(body, parse_float=Decimal)

    def products(self):
        return [Product(self.exchange, p["id"], p["base_currency"], p["quote_currency"],
                        positive(p["quote_increment"]), positive(p["base_increment"]),
                        "disabled" if p.get("trading_disabled") else p["status"])
                for p in self.get("")]

    def trades(self, product, after=None, limit=250):
        cursor = "" if after is None else f"&after={int(after)}"
        return [trade(product, d) for d in self.get(f"/{validate(product)}/trades?limit={int(limit)}{cursor}")]

    def stats(self, product):
        d = self.get(f"/{validate(product)}/stats")
        return MarketStatistics(product, *(Decimal(d[k]) for k in
                                ("open", "high", "low", "last", "volume")))

    def snapshot(self, product):
        d = self.get(f"/{validate(product)}/book?level=3")
        orders = {}
        for key, side in (("bids", "buy"), ("asks", "sell")):
            for price, size, oid in d[key]:
                if not oid or oid in orders:
                    raise ValueError("快照订单编号异常")
                orders[oid] = Order(oid, side, positive(price), positive(size))
        if type(d["sequence"]) is not int:
            raise ValueError("快照序列非法")
        return OrderBookSnapshot(product, d["sequence"], orders, d.get("time"))

    async def events(self, product):
        async with connect("wss://ws-feed.exchange.coinbase.com", max_queue=4,
                           max_size=8 * 1024**2, close_timeout=3) as ws:
            await ws.send(json.dumps(dict(type="subscribe", product_ids=[validate(product)],
                                          channels=["level2_batch", "matches", "heartbeat"])))
            while True:
                yield event(product, await asyncio.wait_for(ws.recv(), 10))
