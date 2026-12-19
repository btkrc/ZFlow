"""独立的本机查询进程。仅管理操作可写入监控配置。"""
from collections import deque
from dataclasses import asdict
from decimal import Decimal as D, InvalidOperation
import hmac
import json
import os
from pathlib import Path
import sqlite3
import threading
import zlib
import time
from typing import Literal

from fastapi import FastAPI, Depends, HTTPException, Query, APIRouter, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response, JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .analytics import Threshold, liquidity, simulate
from .coinbase import Coinbase, validate
from .queries import BudgetError, Window, connect
from .storage import Store
from .terminal import evidence, overlay, public, replay, system_status, terminal
from .rollup import summary

PERIODS = {"1m":60,"5m":300,"15m":900,"1h":3600,"4h":14400,"24h":86400,"7d":604800,"30d":2592000}
def threshold_param():
    return Query(None,gt=0,le=D("1e24"),max_digits=40,decimal_places=16)


def configured(product,value,key):
    raw = value if value is not None else os.getenv("ZFLOW_"+key+"_"+product.replace("-","_"))
    if raw is None:
        return D(0) if key=="MINIMUM" else None
    try:
        n = D(raw)
    except InvalidOperation as exc:
        raise ValueError("阈值格式无效") from exc
    if (not n.is_finite() or n<0 or (not n and key!="MINIMUM")
            or n>D("1e24") or (key=="DEPTH_FRACTION" and n>1)):
        raise ValueError("阈值无效")
    return n

Product = Query(...,pattern=r"^[A-Z0-9.]{1,32}-[A-Z0-9.]{1,32}$")
auth = HTTPBearer(auto_error=False)


def output(data):
    return Response(json.dumps(data,default=str,ensure_ascii=False,allow_nan=False,
                               separators=(",",":")),media_type="application/json")


def create_app(path=None):
    path = Path(path or os.getenv("ZFLOW_DB","data/local.sqlite"))
    app = FastAPI(title="ZFlow 匿名市场研究",version="2.0",description="时间为 Unix 秒，左闭右开，精确小数以字符串返回。")
    api = APIRouter(prefix="/api/v1")
    guard = threading.BoundedSemaphore(1)
    rate = deque(maxlen=120)
    catalog = []
    refreshed = 0

    @app.middleware("http")
    async def limits(request,call_next):
        now = time.monotonic()
        while rate and rate[0]<now-60:
            rate.popleft()
        if len(rate)>=120:
            return JSONResponse({"detail":"请求过快"},429)
        rate.append(now)
        if len(request.url.query)>2048:
            return JSONResponse({"detail":"参数过长"},414)
        if not guard.acquire(False):
            return JSONResponse({"detail":"查询繁忙，请稍后重试"},503)
        try:
            return await call_next(request)
        finally:
            guard.release()

    origins = [x.strip() for x in os.getenv("ZFLOW_ORIGINS","").split(",") if x.strip() and x.strip()!="*"]
    app.add_middleware(CORSMiddleware,allow_origins=origins,allow_methods=["GET","POST"],
                       allow_headers=["Authorization"])

    @app.exception_handler(ValueError)
    async def invalid(request,exc):
        return JSONResponse({"detail":str(exc)},413 if isinstance(exc,BudgetError) else 422)

    @app.exception_handler(LookupError)
    async def unavailable(request,exc):
        return JSONResponse({"detail":str(exc)},404)

    @app.exception_handler(zlib.error)
    async def damaged(request,exc):
        return JSONResponse({"detail":"压缩记录损坏，请检查数据并从可信备份恢复"},503)

    @app.exception_handler(sqlite3.Error)
    async def database(request,exc):
        return JSONResponse({"detail":"数据库不可用或查询超时"},503)

    def admin(credentials: HTTPAuthorizationCredentials | None = Depends(auth)):
        secret = os.getenv("ZFLOW_ADMIN_TOKEN","")
        if len(secret)<24:
            raise HTTPException(403,"本机未启用管理写入")
        if not credentials or not hmac.compare_digest(secret.encode(),credentials.credentials.encode()):
            raise HTTPException(401,"管理凭据错误",headers={"WWW-Authenticate":"Bearer"})

    def window(product:str=Product,exchange:Literal["coinbase"]="coinbase",
               period:Literal["1m","5m","15m","1h","4h","24h","7d","30d"]="1h",
               start:float | None=Query(None,ge=0,le=4102444800),
               end:float | None=Query(None,gt=0,le=4102444800),
               large_size:D | None=threshold_param(),large_value:D | None=threshold_param(),
               depth_fraction:D | None=Query(None,gt=0,le=1,max_digits=18,decimal_places=16),
               minimum:D | None=Query(None,ge=0,le=D("1e24"),max_digits=40,decimal_places=16),
               bucket:int=Query(60,ge=60,le=2592000,multiple_of=60),limit:int=Query(20,ge=1,le=100),
               offset:int=Query(0,ge=0,le=50000)):
        end = end if end is not None else time.time()
        start = start if start is not None else end-PERIODS[period]
        if start<0 or not 0<end-start<=2592000:
            raise ValueError("查询窗口须大于零且不超过 30 天")
        minimum = configured(product,minimum,"MINIMUM")
        threshold = Threshold(configured(product,large_size,"LARGE_SIZE"),configured(product,large_value,"LARGE_VALUE"),
                              configured(product,depth_fraction,"DEPTH_FRACTION"))
        # 使用独立只读连接，整个回答共享一个 WAL 读快照。
        with connect(path) as db:
            yield Window(db,product,start,end,threshold,minimum,bucket,limit,offset)

    def answer(w,data,**extra):
        w.check()
        return output(dict(exchange="coinbase",product=w.p,start=w.start,end=w.end,
                           thresholds=asdict(w.threshold),minimum=w.minimum,data=data,integrity=w.coverage(),**extra))

    @api.get("/health",summary="本地数据库与采集检查点")
    def health():
        with connect(path) as c:
            row = c.execute("SELECT max(ts) FROM checkpoint").fetchone()
            return dict(database="ok",last_checkpoint=row[0],now=time.time())

    @api.get("/exchanges")
    def exchanges():
        return ["coinbase"]

    @api.get("/products",summary="本地市场列表，可显式刷新交易所现货目录")
    def products(remote:bool=False,search:str=Query("",max_length=64),
                 limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0,le=10000)):
        nonlocal catalog,refreshed
        if remote:
            if not catalog or time.monotonic()-refreshed>3600:
                try:
                    catalog = [asdict(x) for x in Coinbase().products()]
                    refreshed = time.monotonic()
                except Exception as exc:
                    raise HTTPException(503,"交易所目录暂不可用") from exc
            items = [x for x in catalog if search.upper() in x["id"]]
            return output(items[offset:offset+limit])
        with connect(path) as c:
            return [x[0] for x in c.execute("""SELECT product FROM monitors WHERE instr(product,?)
                        ORDER BY product LIMIT ? OFFSET ?""",(search.upper(),limit,offset))]

    @api.get("/monitors")
    def monitors():
        with connect(path) as c:
            return dict(c.execute("SELECT * FROM monitors WHERE state!='removed' ORDER BY product LIMIT 100"))

    @api.post("/monitors/{product}/{action}",dependencies=[Depends(admin)])
    def change(product:str,action:Literal["add","pause","resume","remove"]):
        store = Store(path,os.getenv("ZFLOW_MONITORS",""),int(os.getenv("ZFLOW_LIMIT",3)))
        store.change(validate(product),action)
        return store.monitors()

    @api.get("/trades",summary="按交易所成交时间排列的成交，side 为主动方向")
    def trades(w=Depends(window)):
        return answer(w,w.trades(True))

    @api.get("/flow",summary="逐笔、主动订单、过滤前后与累计成交量差")
    def order_flow(w=Depends(window)):
        return answer(w,w.order_flow())

    @api.get("/minutes",summary="增量分钟汇总与高周期归并，仅未过滤逐笔")
    def minutes(request:Request,w=Depends(window)):
        if "minimum" in request.query_params and w.minimum:
            raise ValueError("分钟汇总不支持逐笔金额过滤，请使用 flow")
        w.minimum = D(0)
        return answer(w,summary(w))

    @api.get("/book",summary="聚合快照叠加到窗口末尾的已接收档位变化")
    def book(w=Depends(window)):
        ts,levels = w.latest()
        return answer(w,dict(ts=ts,age_seconds=time.time()-ts,evidence="快照观察",
                             levels={s:v[w.offset:w.offset+w.limit] for s,v in levels.items()}))

    @api.get("/liquidity")
    def depth(w=Depends(window)):
        ts,levels = w.latest()
        return answer(w,dict(ts=ts,**liquidity(levels,w.threshold,w.limit)))

    @api.get("/liquidity/history",summary="按时间倒序的流动性趋势，每页至多 20 帧")
    def history(w=Depends(window)):
        return answer(w,w.history())

    @api.get("/heatmap",summary="真实聚合帧，每页至多 20 帧，每侧最近 100 档")
    @api.get("/snapshots")
    def snapshots(w=Depends(window)):
        return answer(w,w.history(True))

    @api.get("/simulate",summary="使用最近聚合盘口和后续更新模拟吃单")
    def simulation(side:Literal["buy","sell"],amount:D=Query(...,gt=0,le=D("1e24"),max_digits=40,decimal_places=16),
                   unit:Literal["base","quote"]="base",w=Depends(window)):
        ts,levels = w.latest()
        return answer(w,dict(ts=ts,**simulate(levels,side,amount,unit)))

    @api.get("/integrity")
    def integrity(w=Depends(window)):
        return output(w.coverage())

    @api.get("/orders/{order_id}",summary="单个公开订单 ID 的快照和关联成交")
    def order(order_id:str,w=Depends(window)):
        if len(order_id)>128:
            raise ValueError("订单编号过长")
        return answer(w,dict(**w.order(order_id),raw_events=evidence(w,order_id)))

    @api.get("/research",summary="分离快照观察与做市行为候选")
    def research(view:Literal["all","orders","structures","candidates","disappearances"]="all",
                 revision:str | None=Query(None,max_length=64),w=Depends(window)):
        extra = {}
        if revision is not None:
            current = w.research_revision(view)
            if current==revision:
                return output(dict(unchanged=True))
            extra["revision"] = current
        data = w.research()
        if view!="all":
            for key in ("orders","structures","candidates","disappearances"):
                if key!=view:
                    data.pop(key)
        return answer(w,data,**extra)

    @api.get("/agent/market",summary="Agent 市场摘要、成交证据、覆盖率和候选依据")
    def agent(w=Depends(window)):
        try:
            result = w.agent()
        except BudgetError as exc:
            result = dict(flow=summary(w),research=None,filtered=None,active_orders=None,
                          limitation=f"{exc}。仅提供未过滤的分钟汇总，不包含大单、订单归并或过滤结果。")
        return answer(w,result)

    @api.get("/system",summary="本机进程、磁盘和市场心跳观测")
    def system():
        return output(dict(system_status(path),default_product=validate(os.getenv("ZFLOW_DEFAULT") or "BTC-USD")))

    @api.get("/public",summary="公开统计和临时查看，缓存 30 秒，不持久化")
    def temporary(product:str=Product,preview:bool=False,
                  minimum:D | None=Query(None,ge=0,le=D("1e24"),max_digits=40,decimal_places=16)):
        minimum = configured(product,minimum,"MINIMUM")
        try:
            data = public(product,preview)
            # 缓存只保存原始行情，用户的过滤条件互不影响。
            return output(dict(data,minimum=minimum,trades=[t for t in data["trades"] if t["value"]>=minimum]))
        except Exception as exc:
            raise HTTPException(503,"交易所暂时无法提供公开行情") from exc

    @api.get("/terminal",summary="市场终端行情、近期成交与档位更新")
    def dashboard(step:D | None=threshold_param(),quote:bool=False,
                  count:int=Query(12,ge=1,le=50),recent:bool=False,
                  tape_side:Literal["buy","sell"] | None=None,tape_large:bool=False,
                  known:str=Query("",max_length=1400,pattern=r"^[0-9,]*$"),w=Depends(window)):
        return answer(w,terminal(w,step,quote,count,recent,tape_side,tape_large,known))

    @api.get("/replay",summary="按时间倒序的聚合回放帧，每页至多 24 帧")
    def playback(w=Depends(window)):
        frames = replay(w)
        trades,limited = overlay(w,frames)
        coverage = w.coverage()
        coverage["gaps"] = dict(total=len(w.gaps),items=w.gaps)
        return output(dict(product=w.p,start=w.start,end=w.end,data=frames,integrity=coverage,
                           overlay=trades,limited=limited))

    app.include_router(api)
    return app


app = create_app()
