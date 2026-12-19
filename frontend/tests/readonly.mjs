import assert from 'node:assert/strict'
import {createServer} from 'node:http'
import next from 'next'

// 仅用临时凭据和模拟上游验证已构建的只读模式。
process.env.ZFLOW_API_ORIGIN='https://zflow.invalid'
process.env.ZFLOW_WEB_TOKEN='test-only-web-credential'
process.env.ZFLOW_VIEW_PASSWORD='test-only-site-password'
const auth='Basic '+Buffer.from('zflow:'+process.env.ZFLOW_VIEW_PASSWORD).toString('base64')
const original=globalThis.fetch
const calls=[]
globalThis.fetch=async(input,init)=>{
 const req=new Request(input,init)
 if(new URL(req.url).hostname!=='zflow.invalid')return original(input,init)
 calls.push(req)
 if(req.url.endsWith('/products'))return Response.redirect('https://redirect.invalid')
 if(req.url.endsWith('/replay'))return Response.json({}, {status:429})
 return Response.json({price:'0.12345678901234567890'},{headers:{'Set-Cookie':'test=1'}})
}
const app=next({dev:false,hostname:'127.0.0.1'})
await app.prepare()
const server=createServer(app.getRequestHandler())
await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve))
const base='http://127.0.0.1:'+server.address().port
const get=(path,method='GET')=>original(base+path,{method,headers:{Authorization:auth,Cookie:'ignore=1'}})
try {
 assert.equal((await original(base+'/')).status,401)
 assert.equal((await get('/')).status,200)
 assert.equal((await original(base+'/api/v1/system')).status,401)
 assert.equal((await get('/api/v1/monitors')).status,404)
 assert.equal((await get('/api/v1/monitors/INVALID/pause','POST')).status,405)
 assert.equal((await get('/api/v1/orders/a%2Fb')).status,404)
 assert.equal(calls.length,0)
 const response=await get('/api/v1/terminal?product=BTC-USD&limit=20')
 assert.equal(response.status,200)
 assert.equal(response.headers.has('set-cookie'),false)
 assert.equal((await response.json()).price,'0.12345678901234567890')
 assert.equal(calls[0].url,'https://zflow.invalid/api/v1/terminal?product=BTC-USD&limit=20')
 assert.equal(calls[0].headers.get('authorization'),'Bearer test-only-web-credential')
 assert.equal(calls[0].headers.has('cookie'),false)
 assert.equal(calls[0].redirect,'manual')
 assert.equal((await get('/api/v1/products')).status,502)
 assert.equal((await get('/api/v1/replay')).status,429)
 delete process.env.ZFLOW_WEB_TOKEN
 assert.equal((await get('/api/v1/system')).status,503)
 console.log('站点认证、只读白名单、凭据隔离、精度、重定向、限频和缺配置验证通过')
} finally {
 server.closeAllConnections()
 server.close()
 await app.close()
}
