export type Side = 'buy'|'sell'
export type Gap = [number,number|null]
export type Frame = {until?:number,ts:number,buy:[string,string][],sell:[string,string][]}
export type Trade = {ts:number,price:string,size:string,value:string,side:Side,large?:boolean,id?:string,maker?:string,taker?:string}
export type Sample = {ts:number,venue:string,status:string,sequence:number}
export type Level = {price:string,size:string,total:string,wall:boolean}
export type Book = {ts:number,buy:Level[],sell:Level[],bid:string,ask:string,spread:string,buy_depth:string,sell_depth:string}
export type Vol = {count:number,value:string,size:string,large_count:number|null,large_value:string|null}
export type Terminal = {book_error?:string|null,trades:Trade[],changes:Trade[],samples:Sample[],book:Book|null,limited:boolean,
 flow:{count:number,buy:Vol,sell:Vol,cvd:string,net_quote:string,large_value_share:string|null}|null}
export type Market = {product:string,last:number|null,state:string,active:boolean,rate:number|null,heartbeat:number|null,gap:[number,string,number|null]|null}
export type Status = {default_product?:string,collector?:{ts:number,uptime:number,cpu:number|null,memory:number,running:boolean|null}|null,now:number,uptime:number,cpu:number,memory:number,database:number,disk_used:number,disk_total:number,markets:Market[]}
export type Stats = {minimum?:string,last:string,volume:string,change:string,ts:number,trades:Trade[]}
export type Result<T> = {minimum?:string,thresholds?:{quantity:string|null,notional:string|null},overlay?:Trade[],limited?:boolean,product:string,start:number,end:number,data:T,integrity:{gaps:{total:number,items:Gap[]},frame_count:number,pending_trade_ids_market:number,l3_attempts:number,l3_received:number}}
export const displayProduct=(selected:string,configured?:string)=>selected||configured||'BTC-USD'
export const nav = ['市场终端','做市研究','系统状态']
export const periods = ['1m','5m','15m','1h','4h','24h','7d','30d'] as const
export const sideName = {buy:'买入',sell:'卖出'}
export const empty = '暂无可用记录'
export const clock = (n?:number|null)=>n?new Date(n*1000).toLocaleTimeString('zh-CN',{hour12:false}):'暂无'
export const date = (n?:number|null)=>n?new Date(n*1000).toLocaleDateString('zh-CN')+' '+clock(n):'暂无'
export function fmt(n:string|number|null|undefined,digits=8){
 if(n==null||!Number.isFinite(Number(n)))return '暂无'
 if(typeof n==='string' && /^-?\d+(\.\d+)?$/.test(n) && digits===8){
  const [whole,frac]=n.split('.')
  return whole.replace(/\B(?=(\d{3})+(?!\d))/g,',')+(frac?'.'+frac:'')
 }
 const formatted=Number(n).toLocaleString('en-US',{maximumFractionDigits:digits})
 // 非零值不能在界面中变成零，尤其是小额成交和科学计数法返回值。
 return (formatted==='0'||formatted==='-0')&&Number(n)!==0?String(n):formatted
}
export function interrupted(a:number,b:number,gaps:Gap[]){
 return gaps.some(([from,to])=>from<b&&(to===null||to>a))
}
export function pointRange(frames:Frame[],zoom:number){
 const prices=frames.flatMap(f=>[...f.buy.slice(0,35),...f.sell.slice(0,35)].map(([p])=>Number(p)))
 const mids=frames.filter(f=>f.buy.length&&f.sell.length).map(f=>(Number(f.buy[0][0])+Number(f.sell[0][0]))/2)
 if(!prices.length)return null
 const center=mids.length?(Math.min(...mids)+Math.max(...mids))/2:prices[0]
 const spans=prices.map(p=>Math.abs(p-center)).sort((a,b)=>a-b)
 const width=Math.max(spans[Math.floor(spans.length*.85)],...mids.map(p=>Math.abs(p-center)),center*1e-8)*1.12/zoom
 return {lo:center-width,hi:center+width}
}
export const matches = (p:string,search:string,base:string,quote:string)=>{
 const [b,q]=p.split('-')
 return p.includes(search.trim().toUpperCase().replace('/','-'))&&(!base||base===b)&&(!quote||quote===q)
}
export const query = (params:Record<string,string|number|undefined>)=>{
 const q=new URLSearchParams()
 for(const [k,v] of Object.entries(params))if(v!==''&&v!==undefined)q.set(k,String(v))
 return q.toString()
}
export function frameInterval(frames:Frame[]){
 const spans=frames.slice(1).map((f,i)=>f.ts-frames[i].ts).filter(n=>n>0).sort((a,b)=>a-b)
 return spans[Math.floor((spans.length-1)/2)]??5
}
let tail=Promise.resolve()
export function api<T>(path:string,init:RequestInit={}):Promise<T>{
 // 后端单查询并发，避免不同面板互相抢占。
 const run=tail.then(async()=>{
  const response=await fetch('/api/v1/'+path,{cache:'no-store',...init})
  if(response.status===401 && process.env.NEXT_PUBLIC_ZFLOW_READ_ONLY==='1')window.location.replace('/login')
  const body=await response.json().catch(()=>null)
  if(!response.ok||body===null)throw new Error(typeof body?.detail==='string'?body.detail:'请求失败，请检查查询条件及本机 API 连接')
  return body as T
 })
 tail=run.then(()=>{},()=>{})
 return run
}
