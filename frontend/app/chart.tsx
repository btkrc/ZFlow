import {useEffect,useRef,useState} from 'react'
import {Frame,Trade,Gap,frameInterval,clock,fmt,interrupted,pointRange} from './model'
import {Icon} from './icons'

function Price({trades,light,gaps}:{trades:Trade[],light:boolean,gaps:Gap[]}){
 const root=useRef<HTMLDivElement>(null)
 useEffect(()=>{
  let cancelled=false,dispose=()=>{}
  import('lightweight-charts').then(({createChart,LineSeries,ColorType})=>{
   if(cancelled||!root.current)return
   const grid=light?'#dde4ea':'#232e40'
   const chart=createChart(root.current,{autoSize:true,layout:{background:{type:ColorType.Solid,color:'transparent'},textColor:light?'#52637b':'#94a6bc'},grid:{vertLines:{color:grid},horzLines:{color:grid}},timeScale:{timeVisible:true,secondsVisible:true,tickMarkFormatter:(t:number)=>clock(t)},localization:{timeFormatter:(t:number)=>clock(t)}})
   const unique=new Map<number,number>()
   for(const t of [...trades].reverse())unique.set(Math.floor(t.ts),Number(t.price))
   const precision=Math.max(2,...trades.map(t=>t.price.split('.')[1]?.length||0))
   let prev=0,series:ReturnType<typeof chart.addSeries>|undefined
   for(const [t,v] of [...unique].sort((a,b)=>a[0]-b[0])){
    if(!series||interrupted(prev,t,gaps))series=chart.addSeries(LineSeries,{color:light?'#007769':'#34ddbd',lineWidth:2,pointMarkersVisible:true,pointMarkersRadius:2,priceFormat:{type:'price',precision,minMove:10**(-precision)}})
    series.update({time:t as import('lightweight-charts').UTCTimestamp,value:v})
    prev=t
   }
   chart.timeScale().fitContent()
   dispose=()=>chart.remove()
  })
  return ()=>{cancelled=true;dispose()}
 },[trades,light,gaps])
 return <div className="plot" ref={root}/>
}

function Heat({frames,trades,gaps,zoom,power,walls,light,visible,cut}:{frames:Frame[],trades:Trade[],gaps:Gap[],zoom:number,power:number,walls:boolean,light:boolean,visible:boolean,cut:number}){
 const canvas=useRef<HTMLCanvasElement>(null)
 const [tip,setTip]=useState<{x:number,y:number,text:string}|null>(null)
 useEffect(()=>{
  const el=canvas.current!
  const context=el.getContext('2d')!
  const range=pointRange(frames,zoom)
  if(!range)return
  const {hi,lo}=range
  const span=frameInterval(frames),lastFrame=frames.at(-1)!
  const start=frames[0].ts,end=lastFrame.until??lastFrame.ts+span
  const digits=Math.min(10,Math.max(2,Math.ceil(-Math.log10((hi-lo)/10))+1))
  const palette=['#20234c','#32327a','#4244a0','#3d63bc','#2589bd','#0cacab','#37c99e','#a4da6b','#f5d85d']
  const paint=()=>{
   const w=el.clientWidth,h=el.clientHeight,r=devicePixelRatio||1
   el.width=w*r;el.height=h*r;context.scale(r,r)
   const c=context,right=w-Math.min(102,Math.max(73,digits*7+44)),bottom=h-30
   const x=(ts:number)=>(ts-start)/(end-start)*right,y=(price:number)=>(hi-price)/(hi-lo)*bottom
   const color=light?'#54657b':'#92a2bb'
   c.fillStyle=light?'#edf2fb':'#10152c';c.fillRect(0,0,right,bottom)
   c.font='11px Consolas,monospace'
   const maxSize=frames.flatMap(f=>[...f.buy,...f.sell].filter(([p])=>+p>=lo&&+p<=hi).map(([,q])=>+q)).sort((a,b)=>a-b)
   const peak=maxSize[Math.floor(maxSize.length*.98)]||1
   c.save();c.beginPath();c.rect(0,0,right,bottom);c.clip()
   const intervals:Gap[]=[...gaps]
   frames.forEach((f,i)=>{
    const until=frames[i+1]?.ts??end
    if(until-f.ts>span*2)intervals.push([f.ts+span,until])
    if(i>cut)return
    const left=x(f.ts),width=x(Math.min(f.ts+span*2,until))-left
    const bands=new Map<number,number>()
    for(const [price,size] of [...f.buy,...f.sell]){
     const py=Math.floor(y(+price)/4)*4
     if(py>=-3&&py<=bottom)bands.set(py,Math.max(bands.get(py)||0,Number(size)))
    }
    for(const [py,size] of bands){
     const s=Math.min(1,Math.sqrt(size/peak)*power)
     c.fillStyle=palette[Math.floor(s*8)]
     c.globalAlpha=light?.62:.92
     c.fillRect(left,py,width+.3,3.6)
     if(walls&&size>=peak){c.globalAlpha=1;c.fillStyle='#ffe9a1';c.fillRect(left,py+1,width,1.5)}
    }
   })
   c.globalAlpha=1
   for(let i=0;i<9;i++){
    c.fillStyle=light?'#33445520':'#a5c4eb18'
    c.fillRect(right*i/8,0,1,bottom);c.fillRect(0,bottom*i/8,right,1)
   }
   const active=frames.slice(0,cut+1)
   let last=0
   c.beginPath();c.strokeStyle=light?'#172745':'#e4efff';c.lineWidth=1.7
   for(const f of active){
    if(!f.sell.length||!f.buy.length){last=0;continue}
    const py=y((+f.sell[0][0]+ +f.buy[0][0])/2)
    if(!last||interrupted(last,f.ts,intervals))c.moveTo(x(f.ts),py)
    else c.lineTo(x(f.ts),py)
    last=f.ts
   }
   c.stroke()
   if(visible){
    const largest=Math.max(1,...trades.map(t=>+t.value))
    for(const t of trades){
     if(t.ts<start||t.ts>end)continue
     c.beginPath();c.arc(x(t.ts),y(+t.price),1.5+6*Math.sqrt(+t.value/largest),0,Math.PI*2)
     c.fillStyle=t.side==='buy'?'#39efbdbe':'#ff748dcb';c.fill()
    }
   }
   for(const [from,to] of intervals){
    const a=Math.max(0,x(from)),b=Math.min(right,x(to??end))
    if(b<=a)continue
    c.fillStyle=light?'#ece6df':'#312932';c.fillRect(a,0,b-a,bottom)
    c.fillStyle='#d7995a';for(let k=a;k<b;k+=6)c.fillRect(k,0,1,bottom)
    if(b-a>40)c.fillText('缺口',a+6,18)
   }
   if(cut<frames.length-1){
    c.fillStyle=light?'#e7ebf3':'#111926';c.fillRect(x(frames[cut+1].ts),0,right,bottom)
   }
   c.restore()
   c.textBaseline='middle';c.fillStyle=color
   for(let i=0;i<8;i++)c.fillText((hi-(hi-lo)*(i+.5)/8).toFixed(digits),right+8,bottom*(i+.5)/8)
   const ticks=Math.max(2,Math.floor(right/92))
   for(let i=0;i<ticks;i++)c.fillText(clock(start+(end-start)*i/ticks),right*i/ticks+4,bottom+16)
   el.onpointermove=e=>{
    const mx=e.offsetX,my=e.offsetY
    const ts=start+mx/right*(end-start),price=hi-my/bottom*(hi-lo)
    const f=active.filter(a=>a.ts<=ts).at(-1)
    if(!f||mx>right||my>bottom||ts-f.ts>span*2||interrupted(ts,ts+.001,intervals)){setTip(null);return}
    const level=[...f.buy,...f.sell].sort((a,b)=>Math.abs(+a[0]-price)-Math.abs(+b[0]-price))[0]
    if(level)setTip({x:Math.max(4,Math.min(w-195,mx+10)),y:Math.max(2,my-45),text:clock(f.ts)+' 最近档 '+level[0]+' 数量 '+fmt(level[1])})
   }
  }
  const observer=new ResizeObserver(paint);observer.observe(el);paint()
  return ()=>{observer.disconnect();el.onpointermove=null}
 },[frames,trades,gaps,zoom,power,walls,light,visible,cut])
 return <div className="plot relative"><canvas className="h-full w-full" ref={canvas} onPointerLeave={()=>setTip(null)} aria-label="横轴时间，纵轴价格，颜色表示聚合挂单量"/>{tip&&<div className="tooltip" style={{left:tip.x,top:tip.y}}>{tip.text}</div>}</div>
}

export default function Chart({frames,trades,gaps,light,cut,onCut,older,newer,limited}:{frames:Frame[],trades:Trade[],gaps:Gap[],light:boolean,cut:number,onCut:(i:number)=>void,older?:()=>void,newer?:()=>void,limited:boolean}){
 const [price,setPrice]=useState(false),[zoom,setZoom]=useState(1),[power,setPower]=useState(1)
 const [walls,setWalls]=useState(false),[visible,setVisible]=useState(true),[running,setRunning]=useState(false),[full,setFull]=useState(false)
 const n=frames.length
 useEffect(()=>{
  if(!running)return
  if(cut>=n-1){setRunning(false);return}
  const id=setTimeout(()=>onCut(cut+1),700)
  return ()=>clearTimeout(id)
 },[running,cut,n,onCut])
 useEffect(()=>{
  const esc=(e:KeyboardEvent)=>{if(e.key==='Escape')setFull(false)}
  window.addEventListener('keydown',esc);return ()=>window.removeEventListener('keydown',esc)
 },[])
 return <section className={'panel chart '+(full?'expanded':'')}>
  <div className="bar">
   <div className="tabs"><button className={!price?'on':''} onClick={()=>setPrice(false)}><Icon name="heat"/>流动性热力图</button><button className={price?'on':''} onClick={()=>setPrice(true)}><Icon name="line"/>成交价格</button></div>
   <button aria-label="切换放大视图" onClick={()=>setFull(!full)}><Icon name={full?'close':'expand'}/></button>
  </div>
  {!price&&<div className="tools"><div className="flex items-center gap-2">弱<span className="spectrum"/>强</div><label>强度<input aria-label="强度" type="range" min={.2} max={2} step={.1} value={power} onChange={e=>setPower(+e.target.value)}/></label>
   <label><input type="checkbox" checked={visible} onChange={()=>setVisible(!visible)}/>成交</label><label><input type="checkbox" checked={walls} onChange={()=>setWalls(!walls)}/>买卖墙</label>
   <div className="flex items-center gap-2 ml-auto"><button aria-label="缩小价格范围" onClick={()=>setZoom(Math.max(.25,zoom/2))}><Icon name="minus" size={14}/></button>{zoom}x<button aria-label="放大价格范围" onClick={()=>setZoom(Math.min(8,zoom*2))}><Icon name="plus" size={14}/></button></div></div>}
  {price?trades.length?<Price trades={trades} light={light} gaps={gaps}/>:<div className="empty plot">该区间没有已观察成交</div>:n?<Heat {...{frames,trades,gaps,zoom,power,walls,light,visible,cut}}/>:<div className="empty plot">当前窗口无聚合快照</div>}
  <div className="player">
   <button title="更早一页" disabled={!older} onClick={older}><Icon name="back"/></button>
   <button title={running?'暂停':'播放聚合快照'} disabled={n<2} onClick={()=>{if(cut===n-1)onCut(0);setRunning(!running)}}><Icon name={running?'pause':'play'}/></button>
   <button title="更新一页" disabled={!newer} onClick={newer}><Icon name="next"/></button>
   <input aria-label="回放进度" type="range" min={0} max={Math.max(0,n-1)} value={Math.max(0,cut)} disabled={n<2} onChange={e=>{setRunning(false);onCut(+e.target.value)}}/>
   <span>{clock(frames[cut]?.ts)}</span><span>聚合回放 {cut+1}/{n}</span>
  </div>
  {limited&&<small className="notice">成交图仅覆盖最近 1000 笔</small>}
 </section>
}
