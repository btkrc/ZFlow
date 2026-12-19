import test from 'node:test'
import assert from 'node:assert/strict'
import {mergeTape,knownTrades,readWindow,frameInterval,displayProduct,matches,interrupted,pointRange,query,fmt} from '../app/model.ts'

test('展示资产优先使用当前选择，其次使用服务器配置和公开默认值',()=>{
 assert.equal(displayProduct(''),'BTC-USD')
 assert.equal(displayProduct('','ALEO-USD'),'ALEO-USD')
 assert.equal(displayProduct('ETH-USD','ALEO-USD'),'ETH-USD')
})

test('时间边界及开放缺口',()=>{
 assert.equal(interrupted(10,14,[[14,19]]),false)
 assert.equal(interrupted(10,14,[[11,null]]),true)
 assert.equal(interrupted(10,14,[[11,12]]),true)
})
test('交易对搜索、基础币与报价币独立筛选',()=>{
 assert.ok(matches('AAA-USD','aaa/us','AAA','USD'))
 assert.ok(!matches('AAA-USD','aaa','AAA','EUR'))
})
test('价格缩放与空帧',()=>{
 const data=[{ts:1,buy:[['0.01','2']],sell:[['0.02','1']]}]
 assert.equal(pointRange([],1),null)
 assert.ok(pointRange(data,2).hi<pointRange(data,1).hi)
})
test('精确小数不经浮点格式化，空阈值不提交',()=>{
 assert.equal(fmt('0.00000101',4),'0.00000101')
 assert.equal(fmt('1E-12'),'1E-12')
 assert.equal(fmt('12345.123456789123456789'),'12,345.123456789123456789')
 assert.equal(query({product:'AAA-BBB',large_value:'',offset:0}),'product=AAA-BBB&offset=0')
})

test('热力图间隔取实际帧间距的下中位数，单次中断不会拉长正常间隔',()=>{
 assert.equal(frameInterval([1,13,25,110].map(ts=>({ts}))),12)
 assert.equal(frameInterval([1,3,20].map(ts=>({ts}))),2)
})

test('增量明细按成交号对齐，补入迟到成交并移除窗口外记录',()=>{
 const old=[{id:'5',maker:'m',taker:'t'},{id:'3'},{id:'2'}]
 assert.equal(knownTrades(old),'5')
 const update=[{id:'6'},{id:'4'},{id:'3',maker:'x',taker:'y'}]
 const result=mergeTape(old,update,['6','5','5','4','3'])
 assert.deepEqual(result,[update[0],old[0],update[1],update[2]])
 assert.deepEqual(mergeTape(result,[],[]),[])
 assert.throws(()=>mergeTape(result,[],['7']))
 const rows=Array.from({length:110},(_,i)=>({id:String(i)}))
 assert.equal(mergeTape([],rows,rows.map(t=>t.id)).length,100)
})

test('刷新恢复周期、固定截止时间、精确金额和明细筛选',()=>{
 const saved=readWindow('?period=1h&end=1767225600&minimum=0.00000001&large_value=15&side=buy&only=1')
 assert.deepEqual(saved,{period:'1h',end:1767225600,min:'0.00000001',large:'15',side:'buy',only:true})
 assert.equal(readWindow('?period=bad').period,'5m')
 assert.equal(readWindow('?period=24h').end,undefined)
})

test('研究轮询每分钟检查，后台暂停，前台只补一次，历史窗口仅初始查询',async t=>{
 const {pollVisible}=await import('../app/model.ts')
 t.mock.timers.enable({apis:['setTimeout','Date']})
 const doc=Object.assign(new EventTarget(),{hidden:false})
 globalThis.document=doc
 t.after(()=>{delete globalThis.document})
 const tick=async ms=>{t.mock.timers.tick(ms);await Promise.resolve()}
 const visibility=hidden=>{doc.hidden=hidden;doc.dispatchEvent(new Event('visibilitychange'))}
 let calls=0
 const run=async()=>{calls++}
 pollVisible(run,60000,220)()
 const stop=pollVisible(run,60000,220)
 await tick(220)
 assert.equal(calls,1)
 await tick(59999)
 assert.equal(calls,1)
 await tick(1)
 assert.equal(calls,2)
 visibility(true)
 await tick(180000)
 assert.equal(calls,2)
 visibility(false)
 await tick(0)
 assert.equal(calls,3)
 stop()
 const fixed=pollVisible(run,0,220)
 await tick(220)
 visibility(true);visibility(false)
 await tick(120000)
 assert.equal(calls,4)
 fixed()
 const book=pollVisible(run,10000)
 await tick(0);await tick(10000)
 assert.equal(calls,6)
 book()
})

test('在途请求不会重叠，卸载取消后不再调度',async t=>{
 const {pollVisible}=await import('../app/model.ts')
 t.mock.timers.enable({apis:['setTimeout','Date']})
 const doc=Object.assign(new EventTarget(),{hidden:false})
 globalThis.document=doc
 t.after(()=>{delete globalThis.document})
 let finish,calls=0,signal
 const stop=pollVisible(s=>new Promise(resolve=>{calls++;signal=s;finish=resolve}),60000)
 t.mock.timers.tick(0)
 doc.hidden=true;doc.dispatchEvent(new Event('visibilitychange'))
 doc.hidden=false;doc.dispatchEvent(new Event('visibilitychange'))
 t.mock.timers.tick(90000)
 assert.equal(calls,1)
 finish();await Promise.resolve()
 t.mock.timers.tick(0)
 assert.equal(calls,2)
 stop()
 assert.equal(signal.aborted,true)
 finish();await Promise.resolve()
 t.mock.timers.tick(90000)
 assert.equal(calls,2)
})
