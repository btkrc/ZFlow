import {useEffect,useState} from 'react'
import {api,Book,date,displayProduct,empty,fmt,Level,matches,query,Result,sideName,Status,Terminal,Trade,clock} from './model'
import {Icon} from './icons'

export function Modal({name,close,children}:{name:string,close:()=>void,children:React.ReactNode}){
 useEffect(()=>{
  const key=(e:KeyboardEvent)=>{if(e.key==='Escape')close()}
  window.addEventListener('keydown',key)
  return ()=>window.removeEventListener('keydown',key)
 },[close])
 return <div className="shade" onClick={close}><section role="dialog" aria-modal aria-label={name} className="panel modal" onClick={e=>e.stopPropagation()}>
 <div className="bar"><h2>{name}</h2><button aria-label="关闭" onClick={close}><Icon name="close"/></button></div>
 <div className="inside">{children}</div></section></div>
}

export function Picker({status,choose,refresh}:{status?:Status,choose:(p:string)=>void,refresh:()=>void}){
 const readOnly=process.env.NEXT_PUBLIC_ZFLOW_READ_ONLY==='1'
 const [list,setList]=useState<string[]>([]),[search,setSearch]=useState(''),[base,setBase]=useState(''),[quote,setQuote]=useState('')
 const [key,setKey]=useState(''),[msg,setMsg]=useState(''),[busy,setBusy]=useState(false)
 const markets=status?.markets??[]
 useEffect(()=>{api<string[]>('products').then(setList).catch(e=>setMsg(e.message))},[])
 const fetchList=async()=>{
  setBusy(true);setMsg('正在获取 Coinbase 现货目录')
  try{
   const all:string[]=[]
   for(let offset=0;offset<10000;offset+=100){
    const rows=await api<{id:string}[]>('products?remote=true&limit=100&offset='+offset)
    all.push(...rows.map(p=>p.id));if(rows.length<100)break
   }
   setList(old=>Array.from(new Set([...old,...all])).sort());setMsg('已获取 '+all.length+' 个交易对')
  }catch(e){setMsg((e as Error).message)}finally{setBusy(false)}
 }
 const manage=async(p:string,action:string)=>{
  setBusy(true)
  try{
   await api('monitors/'+p+'/'+action,{method:'POST',headers:{Authorization:'Bearer '+key}})
   setMsg('监控配置已更新，已保留历史数据');refresh()
  }catch(e){setMsg((e as Error).message)}finally{setBusy(false)}
 }
 const products=Array.from(new Set([displayProduct('',status?.default_product),...markets.map(m=>m.product),...list]))
 const options=(i:number)=>Array.from(new Set(products.map(p=>p.split('-')[i]))).sort().map(x=><option key={x}>{x}</option>)
 return <>
 <div className="flex gap-2 flex-wrap"><input placeholder="搜索交易对" aria-label="搜索交易对" value={search} onChange={e=>setSearch(e.target.value)}/>
 <select aria-label="基础资产" value={base} onChange={e=>setBase(e.target.value)}><option value="">全部基础资产</option>{options(0)}</select>
 <select aria-label="报价资产" value={quote} onChange={e=>setQuote(e.target.value)}><option value="">全部报价资产</option>{options(1)}</select>
 <button disabled={busy} className="outline" onClick={fetchList}>更新交易所目录</button></div>
 <p>选择市场查看行情，不会自动添加监控。{readOnly?'当前站点仅供查看。':'管理操作需本机授权。'}</p>
 {!readOnly&&<input type="password" autoComplete="off" aria-label="本机管理凭据" placeholder="本机管理凭据（仅本次使用）" value={key} onChange={e=>setKey(e.target.value)}/>}
 <p role="status">{msg}</p>
 <div className="scroll">{products.filter(p=>matches(p,search,base,quote)).map(p=>{
 const state=markets.find(m=>m.product===p)?.state
 return <div className="item" key={p}><button className="choose" onClick={()=>choose(p)}>{p}</button><span>{state==='active'?'监控已启用':state?'已暂停':'临时查看'}</span>
 {!readOnly&&<button disabled={busy||!key} onClick={()=>manage(p,state==='active'?'pause':state?'resume':'add')}>{state==='active'?'暂停':state?'恢复':'添加监控'}</button>}
 {!readOnly&&state&&<button disabled={busy||!key} onClick={()=>manage(p,'remove')}>移除</button>}</div>
 })}</div>
 </>
}

export function OrderBook({book,base,quote,unit,setUnit,step,setStep,count,setCount}:{book?:Book|null,base:string,quote:string,unit:boolean,setUnit:(b:boolean)=>void,step:string,setStep:(s:string)=>void,count:number,setCount:(n:number)=>void}){
 const currency=unit?quote:base
 const max=Math.max(...[book?.buy,book?.sell].map(side=>Number(side?.at(-1)?.total||0)),1e-15)
 function list(levels:Level[],s:string){
  return <div className={'levels '+s}>{levels.map((l,i)=><div key={i} className="level">
   <span className="depthBar" style={{width:100*Number(l.total)/max+'%'}}/>
   <span className={s}>{l.wall&&<i className="wall" title="达到聚合大额阈值"/>}{fmt(l.price)}</span>
   <span>{fmt(l.size)}</span><span>{fmt(l.total)}</span></div>)}</div>
 }
 return <section className="panel orderbook">
 <div className="bar"><h2><Icon name="book"/>聚合订单簿</h2><select aria-label="盘口数量单位" value={Number(unit)} onChange={e=>setUnit(e.target.value==='1')}><option value={0}>{base}</option><option value={1}>{quote}</option></select></div>
 <div className="tools">价格分组<select aria-label="价格分组" value={step} onChange={e=>setStep(e.target.value)}>{['','0.000001','0.00001','0.0001','0.001','0.01','0.1','1','10','100'].map(x=><option value={x} key={x}>{x||'原始精度'}</option>)}</select>
 <select className="ml-auto" aria-label="显示档数" value={count} onChange={e=>setCount(+e.target.value)}>{[6,8,10,15,20,30].map(x=><option key={x} value={x}>{x} 档</option>)}</select></div>
 <div className="level labels"><span>价格 ({quote})</span><span>数量 ({currency})</span><span>累计 ({currency})</span></div>
 {book?<div className="ladder">{list([...book.sell].reverse(),'sell')}
 <div className="spread"><strong>{fmt(book.bid)}</strong><span>价差 {fmt(book.spread)}</span></div>
 {list(book.buy,'buy')}</div>:<div className="empty">该窗口没有聚合盘口</div>}
 </section>
}

export function Tape({data,quote,onOrder,threshold,side,setSide,large,setLarge}:{side:string,setSide:(s:string)=>void,large:boolean,setLarge:(v:boolean)=>void,data?:Terminal,quote:string,onOrder:(id:string)=>void,threshold:string}){
 const [tab,setTab]=useState(0)
 const rows:Trade[]=(tab===0?data?.trades:data?.changes)?.filter(t=>(!side||side===t.side)&&(!large||!threshold||t.large))??[]
 return <section className="panel tape"><div className="bar flex-wrap"><div className="tabs">{['成交明细','档位更新','三级采样'].map((x,i)=><button key={x} onClick={()=>setTab(i)} className={tab===i?'on':''}>{x}</button>)}</div>
 {tab!==2&&<div className="flex items-center gap-3"><label title="在顶部设置大额金额"><input type="checkbox" disabled={!threshold} checked={!!threshold&&large} onChange={()=>setLarge(!large)}/>仅大额</label><select aria-label="买卖方向" value={side} onChange={e=>setSide(e.target.value)}><option value="">双向</option><option value="buy">买方</option><option value="sell">卖方</option></select></div>}</div>
 <div className="scroll">{tab===2?<table><thead><tr><th>请求时间</th><th>交易所时间</th><th>采样状态</th><th>序列号</th></tr></thead><tbody>{data?.samples.map((s,i)=><tr key={i}><td>{clock(s.ts)}</td><td>{s.venue||'未知'}</td><td>{s.status}</td><td>{s.sequence??'未知'}</td></tr>)}</tbody></table>:
 <table><thead><tr><th>时间</th><th>{tab?'挂单方向':'主动方向'}</th><th>价格 ({quote})</th><th>{tab?'档位总量':'成交数量'}</th><th>金额 ({quote})</th>{!tab&&<th>关联订单</th>}</tr></thead>
 <tbody>{rows.slice(0,100).map((r,i)=><tr key={r.id??i}><td>{tab?clock(r.ts):date(r.ts)}</td><td className={r.side}>{tab?(r.side==='buy'?'买盘':'卖盘'):sideName[r.side]}</td><td className={r.side}>{fmt(r.price)}</td><td>{fmt(r.size)}</td><td>{fmt(r.value)}</td>{!tab&&<td>{r.maker?<button className="link" onClick={()=>onOrder(r.maker!)}>挂单</button>:null} {r.taker?<button className="link" onClick={()=>onOrder(r.taker!)}>主动</button>:null}{!r.maker&&!r.taker&&'缺失'}</td>}</tr>)}</tbody></table>}
 {!(tab===2?data?.samples.length:rows.length)&&<div className="empty">{empty}</div>}</div>
 <p>{tab===1?'数量为更新后绝对值，零表示档位消失，原因未知。':tab===2?'采样只反映特定时刻，无法还原逐单生命周期。':'截止时刻前最近 100 笔符合条件的成交，不受分析周期限制。订单关联缺失不推断。'}</p></section>
}

export function Flow({data,base,quote}:{data?:Terminal,base:string,quote:string}){
 const f=data?.flow
 const pct=f?.count?Number(f.buy.size)/(Number(f.buy.size)+Number(f.sell.size))*100:0
 return <section className="panel flow"><div className="bar"><h2><Icon name="research"/>主动成交流</h2><span>{f?.count??'未知'} 笔</span></div>
 {f?.count?<div className="inside">
 <div className="flex justify-between"><b className="buy">主动买入 {pct.toFixed(1)}%</b><b className="sell">{(100-pct).toFixed(1)}% 主动卖出</b></div>
 <div className="volumeBar"><div style={{width:pct+'%'}}/></div>
 <div className="flex justify-between numbers"><span>{fmt(f.buy.size)} {base}</span><span>{fmt(f.sell.size)} {base}</span></div>
 <div className="item">累计成交量差 CVD<b className={Number(f.cvd)>=0?'buy':'sell'}>{fmt(f.cvd)}</b></div>
 <div className="item">主动成交净差额<b>{fmt(f.net_quote,4)} {quote}</b></div>
 <div className="item">大额买入 / 卖出<b>{f.buy.large_count==null?'未设置阈值':f.buy.large_count+' / '+f.sell.large_count+' 笔'}</b></div>
 <div className="item">大额成交额占比<b>{f.large_value_share==null?'未设置阈值':fmt(+f.large_value_share*100,2)+'%'}</b></div>
 <p>按所选周期及最小成交金额统计全部已观察成交，净差额不代表外部资金流。</p></div>:<div className="empty">{!data?'等待窗口统计':!f?'统计不可用':'没有符合条件的成交'}</div>}</section>
}

export function SystemPanel({status}:{status:Status}){
 const service=status.collector
 const bytes=(x:number)=>x==null?'未知':x>1e9?fmt(x/1e9,2)+' GB':fmt(x/1e6,2)+' MB'
 return <section className="panel research"><div className="bar"><h2>系统状态</h2><span>{date(status.now)}</span></div>
 <div className="metrics">{[['采集进程',service?.running==null?'未知':service.running?'运行中':'已停止'],['采集时长',service?Math.floor(service.uptime)+' 秒':'未知'],['采集单核 CPU',service?.cpu!=null?fmt(service.cpu,2)+'%':'未知'],['采集内存',service?bytes(service.memory):'未知'],['API 运行时间',Math.floor(status.uptime)+' 秒'],['API 单核 CPU',fmt(status.cpu,2)+'%'],['API 内存',bytes(status.memory)],['数据库',bytes(status.database)],['磁盘使用',bytes(status.disk_used)+' / '+bytes(status.disk_total)]].map(([k,v])=><div key={k}>{k}<strong>{v}</strong></div>)}</div>
 <div className="scroll"><table><thead><tr>{['监控市场','采集状态','WebSocket 心跳','每秒消息','最后写入','最近缺口','恢复时间'].map(x=><th key={x}>{x}</th>)}</tr></thead><tbody>
 {status.markets.map(m=><tr key={m.product}><td>{m.product}</td><td>{m.state==='paused'?'暂停':m.active?'近期写入':'未见近期写入'}</td><td>{m.heartbeat?clock(m.heartbeat):'近期未见'}</td><td>{fmt(m.rate,2)}</td><td>{date(m.last)}</td><td title={m.gap?.[1]}>{date(m.gap?.[0])}</td><td>{m.gap&&!m.gap[2]?'未恢复':date(m.gap?.[2])}</td></tr>)}</tbody></table></div>
 <p>采集状态依据近 25 秒的检查点和已知中断判断，心跳来自实际记录。采集进程指标为最近一次上报值，旧数据库无记录时显示未知。</p></section>
}

type Estimate={ts:number,average_price:string|null,filled_base:string,filled_quote:string,remaining:string,
 sufficient:boolean,impact_vs_best:string|null,levels_used:number,worst_price:string|null,disclaimer:string}

export function Simulation({params,base,quote}:{params:string,base:string,quote:string}){
 const [side,direction]=useState('buy'),[unit,setUnit]=useState('base'),[amount,input]=useState('')
 const [estimate,set]=useState<Estimate>(),[busy,wait]=useState(false),[error,fail]=useState('')
 const calculate=async()=>{
  wait(true);fail('');set(undefined)
  try{
   const r=await api<Result<Estimate>>('simulate?'+params+'&'+query({side,unit,amount}))
   set(r.data)
  }catch(e){fail((e as Error).message)}finally{wait(false)}
 }
 return <form onSubmit={e=>{e.preventDefault();calculate()}} onChange={()=>{set(undefined);fail('')}}>
 <p>按打开面板时的查询截止时间模拟，仅使用本市场可见盘口，不会发送交易指令。</p>
 <fieldset disabled={busy} className="flex flex-wrap gap-2">
 <select aria-label="模拟方向" value={side} onChange={e=>direction(e.target.value)}><option value="buy">买入</option><option value="sell">卖出</option></select>
 <select aria-label="模拟单位" value={unit} onChange={e=>setUnit(e.target.value)}><option value="base">数量 ({base})</option><option value="quote">金额 ({quote})</option></select>
 <input aria-label="模拟输入" placeholder="输入正数" type="number" required min="0" step="any" value={amount} onChange={e=>input(e.target.value)}/>
 <button className="outline" disabled={!amount||Number(amount)<=0}>{busy?'计算中':'计算模拟结果'}</button>
 </fieldset>
 {error&&<p role="alert">{error}</p>}
 {estimate&&<div role="status">
 <p>{date(estimate.ts)}　{estimate.sufficient?'可见深度充足':'可见深度不足，剩余 '+fmt(estimate.remaining)+' '+(unit==='base'?base:quote)}</p>
 <div className="item">预计均价 ({quote})<b>{fmt(estimate.average_price,12)}</b></div>
 <div className="item">预计成交数量 ({base})<b>{fmt(estimate.filled_base,16)}</b></div>
 <div className="item">预计成交金额 ({quote})<b>{fmt(estimate.filled_quote,16)}</b></div>
 <div className="item">消耗档数 / 最差价格<b>{estimate.levels_used} / {fmt(estimate.worst_price)}</b></div>
 <div className="item">相对最优价冲击<b>{estimate.impact_vs_best==null?'未知':fmt(Number(estimate.impact_vs_best)*100,8)+'%'}</b></div>
 <p>{estimate.disclaimer}</p></div>}
 </form>
}
