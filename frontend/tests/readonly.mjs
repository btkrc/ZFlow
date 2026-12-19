import assert from 'node:assert/strict'
import {createServer} from 'node:http'
import next from 'next'
import {createHmac} from 'node:crypto'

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
let cookie=''
const get=(path,method='GET')=>original(base+path,{method,redirect:'manual',headers:{Authorization:auth,Cookie:cookie}})
const origin=base.replace('http:','https:')
const login=(password,source=origin)=>original(base+'/auth/login',{
 method:'POST',headers:{Origin:source},body:new URLSearchParams({password})
})
const password=process.env.ZFLOW_VIEW_PASSWORD
try {
 const home=await get('/')
 assert.equal(home.status,307)
 assert.equal(new URL(home.headers.get('location'),base).pathname,'/login')
 assert.equal(home.headers.has('www-authenticate'),false)
 const page=await (await get('/login')).text()
 assert.match(page,/type="password"/)
 assert.ok(!page.includes(password) && !page.includes(process.env.ZFLOW_WEB_TOKEN))
 assert.equal((await get('/api/v1/system')).status,401)
 assert.equal((await login(password,'https://other.invalid')).status,403)
 assert.equal((await login('wrong')).status,401)
 const responseLogin=await login(password)
 assert.equal(responseLogin.status,200)
 const set=responseLogin.headers.get('set-cookie')
 for(const attr of ['HttpOnly','Secure','SameSite=lax','Max-Age=2592000','Path=/'])assert.ok(set.toLowerCase().includes(attr.toLowerCase()))
 assert.ok(!set.includes(password) && !set.includes(process.env.ZFLOW_WEB_TOKEN))
 cookie=set.split(';')[0]
 assert.match(cookie,/^__Host-zflow=/)
 const saved=cookie
 cookie=saved.slice(0,-1)+(saved.endsWith('a')?'b':'a')
 assert.equal((await get('/api/v1/system')).status,401)
 assert.equal((await get('/')).status,307)
 const key=createHmac('sha256',process.env.ZFLOW_WEB_TOKEN).update('zflow/viewer/v1:').update(password).digest()
 const expired=(Math.floor(Date.now()/1000)-1)+'.'+saved.split('.')[1]
 cookie='__Host-zflow='+expired+'.'+createHmac('sha256',key).update(expired).digest('base64url')
 assert.equal((await get('/api/v1/system')).status,401)
 cookie=saved
 process.env.ZFLOW_VIEW_PASSWORD=password+'changed'
 assert.equal((await get('/api/v1/system')).status,401)
 assert.equal((await get('/')).status,307)
 process.env.ZFLOW_VIEW_PASSWORD=password
 assert.equal((await get('/')).status,200)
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
 const logout=await original(base+'/auth/logout',{method:'POST',headers:{Origin:origin,Cookie:cookie},redirect:'manual'})
 assert.equal(logout.status,303)
 assert.match(logout.headers.get('set-cookie'),/Max-Age=0/)
 cookie=''
 assert.equal((await get('/')).status,307)
 assert.equal((await get('/api/v1/system')).status,401)
 for(let i=0;i<5;i++)assert.equal((await login('wrong')).status,401)
 const blocked=await login(password)
 assert.equal(blocked.status,429)
 assert.ok(Number(blocked.headers.get('retry-after'))>0)
 delete process.env.ZFLOW_WEB_TOKEN
 assert.equal((await get('/api/v1/system')).status,503)
 console.log('站点认证、只读白名单、凭据隔离、精度、重定向、限频和缺配置验证通过')
} finally {
 server.closeAllConnections()
 server.close()
 await app.close()
}
