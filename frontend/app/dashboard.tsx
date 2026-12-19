'use client'

import {useCallback,useEffect,useRef,useState} from 'react'
import {api,clock,date,displayProduct,fmt,Frame,nav,periods,query,Result,Stats,Status,Terminal,Trade,knownTrades,mergeTape,readWindow,pollVisible} from './model'
import {Icon,Logo} from './icons'
import {Flow,Modal,OrderBook,Picker,SystemPanel,Tape,Simulation} from './panels'
import {Evidence,Research} from './research'
import Chart from './chart'

const glyphs=['terminal','research','system'] as const
const timeNames=['1 分','5 分','15 分','1 时','4 时','24 时','7 天','30 天']
export default function Dashboard(){
 const [section,select]=useState(0),[light,theme]=useState(false),[picker,open]=useState(false),[id,inspect]=useState('')
 const [product,setProduct]=useState(''),[status,system]=useState<Status>(),[period,range]=useState<string>('5m')
 const [end,anchor]=useState<number>(),[stamp,stampInput]=useState(''),[page,setPage]=useState(0)
 const [large,threshold]=useState(''),[min,minimum]=useState(''),[unit,setUnit]=useState(false),[step,setStep]=useState(''),[count,setCount]=useState(8)
 const [series,frames]=useState<Result<Frame[]>>(),[market,setMarket]=useState<Result<Terminal>>(),[stats,setStats]=useState<Stats>()
 const [side,setSide]=useState(''),[only,setOnly]=useState(false)
 const tape=useRef<{key:string,rows:Trade[]}>({key:'',rows:[]})
 const [error,fail]=useState(''),[network,connection]=useState(''),[loading,load]=useState(false),[cut,seek]=useState(-1)
 const [refresh,update]=useState(0)
 const refreshAll=useCallback(()=>update(n=>n+1),[])
 useEffect(()=>{
  theme(localStorage.getItem('zflow-theme')==='light')
  const saved=readWindow(location.search)
  range(saved.period);threshold(saved.large);minimum(saved.min);anchor(saved.end);setSide(saved.side);setOnly(saved.only)
  const initial=new URLSearchParams(location.search).get('product')
  if(initial&&/^[A-Z0-9.]+-[A-Z0-9.]+$/.test(initial))setProduct(initial)
 },[])
 const replaying=section===0&&(page>0||cut>=0)
 const fixed=!!end&&section!==2
 const pauseStatus=section===1||fixed||replaying
 const needsStatus=!status||!!network
 useEffect(()=>{
  if(pauseStatus&&!needsStatus)return
  return pollVisible(async signal=>{
   try{
    const s=await api<Status>('system',{signal})
    if(signal.aborted)return
    system(s);connection('')
    setProduct(old=>displayProduct(old,s.default_product))
   }catch{if(!signal.aborted)connection('无法连接采集数据库，请检查本机 API 与 ZFLOW_DB')}
  },pauseStatus?0:10000)
 },[pauseStatus,pauseStatus&&needsStatus,refresh])
 useEffect(()=>{
  if(!product)return
  const url=new URL(location.href)
  const filters={product,period,end,minimum:min,large_value:large,side,only:only?'1':''}
  for(const [key,value] of Object.entries(filters)){
   if(value==null||value==='')url.searchParams.delete(key)
   else url.searchParams.set(key,String(value))
  }
  window.history.replaceState(null,'',url)
 },[product,period,end,large,min,side,only])
 const state=status?.markets.find(x=>x.product===product)
 const preview=!!status&&!state&&!end
 const live=!!state?.active&&!end&&!network
 const until=end??(live?status?.now:state?.last?state.last:undefined)
 const rollingStudy=section===1&&live
 const params=query({product,period,end:rollingStudy?undefined:until,large_value:large,minimum:min})
 const [base,quote]=product.split('-')
 const choose=(p:string)=>{
  setSide('');setOnly(false)
  open(false);select(0);setProduct(p);setPage(0);anchor(undefined);stampInput('');seek(-1)
  setMarket(undefined);frames(undefined);setStats(undefined);setUnit(false);setStep('');threshold('');minimum('');refreshAll()
 }
 const [evidenceParams,pin]=useState('')
 const showOrder=(order:string)=>{pin(params);inspect(order)}
 const [simulation,simulate]=useState(''),[replayError,reportReplay]=useState('')
 const enabled=!!product&&!!status&&section===0&&!preview&&!!until
 const tapeKey=JSON.stringify([product,end,min,large,side,only])
 const terminalPath='terminal?'+params+'&'+query({step,quote:String(unit),count,limit:100,recent:'true',tape_side:side,tape_large:String(only)})
 const replayPath='replay?'+query({product,period,end:until,minimum:min,limit:24,offset:page*24})
 useEffect(()=>{
  fail('');load(false)
  if(!enabled){setMarket(undefined);return}
  return pollVisible(async signal=>{
   load(true)
   try{
    const previous=tape.current.key===tapeKey?tape.current.rows:[]
    const known=knownTrades(previous)
    const a=await api<Result<Terminal>>(terminalPath+(known?'&'+query({known}):''),{signal})
    if(signal.aborted)return
    if(!a.data.tape_ids)throw new Error('后端尚未支持独立成交明细，请更新 API')
    const rows=mergeTape(previous,a.data.trades,a.data.tape_ids)
    tape.current={key:tapeKey,rows}
    setMarket({...a,data:{...a.data,trades:rows}})
   }catch(e){if(!signal.aborted){fail((e as Error).message);setMarket(undefined)}}
   finally{if(!signal.aborted)load(false)}
  },0,220)
 },[terminalPath,enabled,refresh,tapeKey])
 useEffect(()=>{
  reportReplay('')
  if(!enabled){frames(undefined);return}
  return pollVisible(async signal=>{
   try{
    const b=await api<Result<Frame[]>>(replayPath,{signal})
    if(!signal.aborted){frames({...b,data:[...b.data].reverse()});seek(-1)}
   }catch(e){if(!signal.aborted){reportReplay((e as Error).message);frames(undefined)}}
  },0,220)
 },[replayPath,enabled,refresh])
 useEffect(()=>{
  if(!product||!status||(!live&&!preview)||section!==0){setStats(undefined);return}
  if(replaying)return
  return pollVisible(async signal=>{
   try{
    const r=await api<Stats>('public?'+query({product,preview:String(preview),minimum:preview?min:undefined}),{signal})
    if(!signal.aborted)setStats(r)
   }catch{if(!signal.aborted)setStats(undefined)}
  },60000,1200)
 },[product,preview,live,section,!!status,refresh,preview?min:'',replaying])
 const visible=market?.product===product&&!preview?market:undefined
 const data=visible?.data
 const chart=series?.product===product&&!preview?series:undefined
 const points=chart?.data??[]
 const moveCut=useCallback((n:number)=>seek(n===points.length-1?-1:n),[points.length])
 const idx=cut<0?points.length-1:Math.min(points.length-1,cut)
 const trades=preview?stats?.trades??[]:data?.trades??[]
 const chartTrades=(chart?.overlay??[]).filter(t=>(idx===points.length-1||t.ts<=points[idx].ts))
 const latest=preview?undefined:data?.latest
 const toHistory=(v?:number)=>{anchor(v);setPage(0);seek(-1);frames(undefined);setMarket(undefined);setStats(undefined)}
 const statusText=network?'连接异常':preview?'临时查看':rollingStudy?'滚动研究':replaying?'历史回放':live?'实时采集':until?'历史窗口':'等待数据'
 const control={unit,setUnit,step,setStep,count,setCount,base,quote}
 return <div className={'app '+(light?'light':'')}>
 <header><div className="shell head">
  <Logo/>
  <nav>{nav.map((n,i)=><button key={n} onClick={()=>select(i)} className={i===section?'on':''}><Icon name={glyphs[i]}/>{n}</button>)}</nav>
  <div className="actions"><span className={'signal '+(live?'live':'')}><i/>{statusText}</span>
  <button className="square" title="切换主题" aria-label="切换主题" onClick={()=>{localStorage.setItem('zflow-theme',light?'dark':'light');theme(!light)}}><Icon name={light?'moon':'sun'}/></button>
  <button className="outline" onClick={()=>open(true)}><Icon name="manage"/>{process.env.NEXT_PUBLIC_ZFLOW_READ_ONLY==='1'?'市场':'监控管理'}</button>
  {process.env.NEXT_PUBLIC_ZFLOW_READ_ONLY==='1'&&<form action="/auth/logout" method="post"><button className="outline">退出登录</button></form>}</div>
 </div></header>
 <main className="shell">
 {network&&<div className="alert">{network}<button onClick={refreshAll}>重试</button></div>}
 {section===2?(status?<SystemPanel status={status}/>:<div className="empty">等待系统数据</div>):<>
 <section className="panel ticker">
 <button className="pair" onClick={()=>open(true)}><span className="coin">C</span><span><strong>{product?base+' / '+quote:'选择市场'} <Icon name="down"/></strong><small>Coinbase Exchange</small></span></button>
 <div className="metrics">
 <div>{live||preview?'最近成交价':'截止前末笔成交'}<strong className={'current '+(latest?.side||'')}>{fmt(latest?.price??stats?.last)}</strong></div>
 <div>24h 涨跌幅<strong className={stats?.change?(+stats.change>=0?'buy':'sell'):''}>{stats?.change!=null?fmt(stats.change,2)+'%':'暂无'}</strong></div>
 <div>24h 成交量 ({base})<strong>{fmt(stats?.volume,2)}</strong></div>
 <div>买卖价差<strong>{fmt(data?.book?.spread)}</strong></div>
 <div>买盘 / 卖盘深度 ({base})<strong><span className="buy">{fmt(data?.book?.buy_depth,2)}</span> / <span className="sell">{fmt(data?.book?.sell_depth,2)}</span></strong></div>
 <div>{rollingStudy?'进入时检查点':'最后更新'}<strong>{clock(data?.book?.ts??stats?.ts??state?.last)}</strong></div>
 </div>
 </section>
 <div className="toolbar">
 <div className="periods">{periods.map((v,i)=><button key={v} className={period===v?'chosen':''} onClick={()=>{range(v);setPage(0);seek(-1);frames(undefined);setMarket(undefined)}}>{timeNames[i]}</button>)}</div>
 <div className="filters">
 <label>大额<input type="number" aria-label="大额报价金额" min="0" placeholder={visible?.thresholds?.notional||quote||'金额'} value={large} onChange={e=>threshold(e.target.value)}/></label>
 <label>最小成交<input type="number" aria-label="最小成交金额" min="0" placeholder={visible?.minimum||stats?.minimum||'0'} value={min} onChange={e=>minimum(e.target.value)}/></label>
 {section===0&&!preview&&<button className="outline" disabled={!data?.book||loading||!!network} onClick={()=>simulate(params)}>市价模拟</button>}
 <details><summary><Icon name="clock"/>{rollingStudy?'滚动窗口':until?date(until):'查询历史'}<Icon name="down" size={13}/></summary>
 <div className="popover"><label>历史截止时间<input type="datetime-local" step="1" value={stamp} onChange={e=>stampInput(e.target.value)}/></label>
 <button disabled={!stamp} className="outline" onClick={e=>{toHistory(new Date(stamp).getTime()/1000);e.currentTarget.closest('details')!.open=false}}>查询历史</button>
 <button onClick={e=>{toHistory();refreshAll();e.currentTarget.closest('details')!.open=false}}>返回最新</button></div>
 </details>
 <button className="square" aria-label="刷新" onClick={refreshAll}><Icon name="refresh"/></button>
 </div></div>
 {section===1?product&&status&&<Research rolling={rollingStudy} refresh={refresh} key={JSON.stringify([product,period,end,large,min])} params={params} onOrder={showOrder}/>:<>
 {replayError&&<div className="alert">回放加载失败，{replayError}</div>}
 {data?.book_error&&<div className="alert">{data.book_error}</div>}
 {visible&&<div className="bar flex-wrap"><span>数据完整性　窗口中断 {visible.integrity.gaps.total} 次　该交易对待补成交号 {visible.integrity.pending_trade_ids_market} 个</span><span>三级快照成功 {visible.integrity.l3_received} / {visible.integrity.l3_attempts}　仅统计已观察数据</span></div>}
 {error&&<div className="alert">{error}</div>}
 {preview?<section className="panel"><h2 className="bar">临时查看，不启动采集</h2><div className="scroll"><table><thead><tr><th>时间</th><th>主动方向</th><th>价格</th><th>数量</th></tr></thead><tbody>{trades.map(t=><tr key={t.id}><td>{clock(t.ts)}</td><td className={t.side}>{t.side==='buy'?'买入':'卖出'}</td><td>{t.price}</td><td>{t.size}</td></tr>)}</tbody></table>{!stats&&<div className="empty">暂无公开行情，请稍后重试</div>}</div></section>:
 <div className="workspace" aria-busy={loading}>
 <Chart frames={points} trades={chartTrades} light={light} cut={idx} onCut={moveCut} gaps={chart?.integrity.gaps.items??[]} limited={!!chart?.limited}
 older={chart&&chart.integrity.frame_count>(page+1)*24?()=>setPage(page+1):undefined} newer={page?()=>setPage(page-1):undefined}/>
 <OrderBook {...control} book={data?.book}/>
 <Tape side={side} setSide={setSide} large={only} setLarge={setOnly} data={data} quote={quote} threshold={large||visible?.thresholds?.notional||visible?.thresholds?.quantity||''} onOrder={showOrder}/>
 <Flow data={data} base={base} quote={quote}/>
 </div>}
 <footer>{loading?'更新中':statusText}　{visible?'窗口内快照 '+visible.integrity.frame_count+' 帧':'仅使用匿名公开行情'}<span>聚合回放仅作用于图表，盘口及统计按窗口展示。</span><a href="https://www.tradingview.com/" target="_blank" rel="noreferrer">TradingView Lightweight Charts™ Copyright (c) 2026 TradingView, Inc.</a></footer>
 </>}
 </>}
 </main>
 {simulation&&<Modal name="市价成交模拟" close={()=>simulate('')}><Simulation params={simulation} base={base} quote={quote}/></Modal>}
 {picker&&<Modal name="市场与监控管理" close={()=>open(false)}><Picker status={status} choose={choose} refresh={refreshAll}/></Modal>}
 {id&&<Modal name="关联订单证据" close={()=>inspect('')}><Evidence id={id} params={evidenceParams}/></Modal>}
 </div>
}
