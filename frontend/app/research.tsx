import {useEffect,useState} from 'react'
import {Result,api,date,empty,fmt,pollVisible} from './model'

type Layer={bid_id:string,ask_id:string,bid_size:string,ask_size:string,distance:string,distance_ratio:string,quantity_ratio:string,value_ratio:string}
type Entry={id?:string,old_id?:string,new_id?:string,type?:string,side?:string,initial_observed?:string,last_price?:string,last_size?:string,observed_fill?:string,observations?:number,terminal?:string,visible_at_last_sample?:boolean,time?:number,first_seen?:number,last_seen?:number,from_time?:number,to_time?:number,observed_span?:number,center?:string,movement?:string,layers?:Layer[],basis?:string,old_size?:string,new_size?:string,old_price?:string,new_price?:string,reason?:string,evidence:string}
type View='orders'|'structures'|'candidates'|'disappearances'
type Study={samples:number,comparable_intervals:number,limitation:string}&Record<View,{total:number,items:Entry[]}>
const views:Record<View,string>={structures:'对称报价',orders:'大单追踪',candidates:'补单与迁移候选',disappearances:'不再可见'}
export function Research({params,onOrder,rolling,refresh}:{rolling:boolean,refresh:number,params:string,onOrder:(id:string)=>void}){
 const [view,setView]=useState<View>('structures'),[page,setPage]=useState(0),[result,set]=useState<Study>(),[err,fail]=useState('')
 useEffect(()=>{
  let revision='init'
  return pollVisible(async signal=>{
   try{
    const path='research?'+params+'&limit=10&offset='+page*10+(rolling?'&revision='+revision:'')
    const r=await api<(Result<Study>&{revision?:string})|{unchanged:true}>(path,{signal})
    if(signal.aborted)return
    fail('')
    if('unchanged' in r)return
    revision=r.revision??'init'
    set(r.data)
   }catch(e){if(!signal.aborted)fail((e as Error).message)}
  },rolling?60000:0,220)
 },[params,page,rolling,refresh])
 const link=(id:string)=><button title={id} className="link" onClick={()=>onOrder(id)}>{id.slice(0,12)}</button>
 return <section className="panel research">
 <div className="bar"><h2>做市行为研究</h2>{result&&<span>有效三级快照 {result.samples} 帧，可比较区间 {result.comparable_intervals} 个</span>}</div>
 <div className="tabs">{Object.entries(views).map(([k,v])=><button key={k} className={view===k?'on':''} onClick={()=>{setView(k as View);setPage(0)}}>{v} {result?.[k as View].total}</button>)}</div>
 <p>{result?.limitation} 大单追踪可按数量、金额或同侧深度占比设置阈值。选择订单编号查看关联证据。</p>
 {err&&<div className="alert">{err}{result?'，保留上次结果':''}</div>}
 {!result?err?null:<div className="empty">正在读取快照</div>:!result[view].items.length?<div className="empty">{result.samples?empty:'该窗口没有成功的三级快照，无法判断订单行为。'}</div>:result[view].items.map((x,i)=>
 <article key={i}>
 <div className="flex gap-4 items-center flex-wrap"><span className="tag">{x.evidence}</span><b>{x.type||(x.layers?x.layers.length+' 层报价':x.side==='buy'?'买方挂单':'卖方挂单')}</b>{date(x.time??x.first_seen??x.from_time)}{(x.last_seen||x.to_time)?' 至 '+date(x.last_seen??x.to_time):''}
 {x.id&&link(x.id)}{x.old_id&&link(x.old_id)}{x.new_id&&link(x.new_id)}</div>
 {x.layers?<><p>中心 {fmt(x.center)}　观察跨度 {fmt(x.observed_span,1)} 秒　迁移 {x.movement||'未知'}</p>
 <div className="scroll"><table><thead><tr>{['买单','卖单','买量','卖量','数量比','名义金额比','中心距离','距离比'].map(v=><th key={v}>{v}</th>)}</tr></thead><tbody>{x.layers.map((l,j)=><tr key={j}><td>{link(l.bid_id)}</td><td>{link(l.ask_id)}</td>{[l.bid_size,l.ask_size,l.quantity_ratio,l.value_ratio,l.distance,l.distance_ratio].map((v,k)=><td key={k}>{fmt(v,6)}</td>)}</tr>)}</tbody></table></div></>:x.id?<p>首次观察量 {fmt(x.initial_observed)}　最近价格 {fmt(x.last_price)}　最近剩余 {fmt(x.last_size)}　已观察成交 {fmt(x.observed_fill)}　终态 {x.terminal}</p>:<p>原价格 {fmt(x.old_price)}　原数量 {fmt(x.old_size)}　已观察成交 {fmt(x.observed_fill)}　{x.new_id?'新价 '+fmt(x.new_price)+'　新量 '+fmt(x.new_size)+'　'+x.movement:'消失原因未知'}</p>}
 <p>{x.basis}</p>
 </article>)}
 <div className="bar"><button disabled={!page} onClick={()=>{set(undefined);setPage(page-1)}}>上一页</button>第 {page+1} 页<button disabled={!result||(page+1)*10>=result[view].total} onClick={()=>{set(undefined);setPage(page+1)}}>下一页</button></div>
 </section>
}

export function Evidence({id,params}:{id:string,params:string}){
 const [raw,set]=useState('正在读取关联记录')
 useEffect(()=>pollVisible(async signal=>{
  try{
   const r=await api<Result<unknown>>('orders/'+encodeURIComponent(id)+'?'+params+'&limit=100',{signal})
   if(!signal.aborted)set(JSON.stringify(r.data,null,2))
  }catch(e){if(!signal.aborted)set((e as Error).message)}
 },0),[id,params])
 return <><h3>{id}</h3><p>按公开订单 ID 查询，显示窗口内最多 100 条快照与各侧成交记录。未见记录不代表撤单。</p><pre>{raw}</pre></>
}
