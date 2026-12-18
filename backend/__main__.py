"""本机管理入口，依靠系统账号和数据目录权限隔离。"""
import argparse
import asyncio
import json
import logging
import os
from pathlib import Path
import signal

from .coinbase import Coinbase, validate
from .collector import serve, setting
from .storage import Store


async def run(store,seconds):
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT,signal.SIGTERM):
        signal.signal(sig,lambda *_: loop.call_soon_threadsafe(stop.set))
    if seconds:
        loop.call_later(seconds,stop.set)
    await serve(Coinbase(),store,stop)


def main():
    parser = argparse.ArgumentParser(description="ZFlow 匿名采集服务")
    parser.add_argument("action", choices=["run","list","add","pause","resume","remove","stats","status","products"])
    parser.add_argument("product",nargs="?")
    parser.add_argument("--seconds",type=int,default=0)
    parser.add_argument("--limit",type=int,default=100)
    args = parser.parse_args()
    if not 1<=args.limit<=1000 or args.seconds<0:
        parser.error("数量或时长无效")
    logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(message)s")
    if args.action=="products":
        for product in Coinbase().products():
            if not args.product or args.product in product.id:
                print(product)
        return
    path = Path(os.getenv("ZFLOW_DB","data/local.sqlite"))
    path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    store = Store(path,os.getenv("ZFLOW_MONITORS",""),setting("LIMIT",3,1,10))
    if args.action=="run":
        asyncio.run(run(store,args.seconds))
    elif args.action=="list":
        print(store.monitors())
    elif not args.product:
        parser.error("请指定交易对")
    elif args.action=="status":
        print(json.dumps(store.status(validate(args.product)),ensure_ascii=False))
    elif args.action=="stats":
        print(json.dumps(store.stats(validate(args.product),args.limit),ensure_ascii=False,default=str))
    else:
        store.change(validate(args.product),args.action)


if __name__=="__main__":
    main()
