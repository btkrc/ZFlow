import test from 'node:test'
import assert from 'node:assert/strict'
import {frameInterval,displayProduct,matches,interrupted,pointRange,query,fmt} from '../app/model.ts'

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
