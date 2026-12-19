import {createHash,createHmac,randomBytes,timingSafeEqual} from 'node:crypto'

export const sessionName='__Host-zflow'
export const lifetime=30*24*60*60
export const cookieOptions={httpOnly:true,secure:true,sameSite:'lax',path:'/'} as const
export const noStore={'Cache-Control':'private, no-store'}

function credentials(){
  const password=process.env.ZFLOW_VIEW_PASSWORD
  const token=process.env.ZFLOW_WEB_TOKEN
  if(!password || password.length<16 || !token)return
  // 会话绑定当前密码和只读密钥，浏览器只获得随机值、到期时间和签名。
  const key=createHmac('sha256',token).update('zflow/viewer/v1:').update(password).digest()
  return {password,key}
}
export function configured(){return !!credentials()}
const digest=(value:string)=>createHash('sha256').update(value).digest()
const sign=(data:string,key:Buffer)=>createHmac('sha256',key).update(data).digest('base64url')

export function issueSession(input:string){
  const auth=credentials()
  if(!auth || !timingSafeEqual(digest(input),digest(auth.password)))return
  const data=(Math.floor(Date.now()/1000)+lifetime)+'.'+randomBytes(16).toString('base64url')
  return data+'.'+sign(data,auth.key)
}

export function validSession(value?:string){
  const auth=credentials()
  if(!auth || !value || !/^\d{10}\.[\w-]{22}\.[\w-]{43}$/.test(value))return false
  const [expires,nonce,signature]=value.split('.')
  const remaining=Number(expires)-Math.floor(Date.now()/1000)
  return remaining>0 && remaining<=lifetime &&
    timingSafeEqual(Buffer.from(signature),Buffer.from(sign(expires+'.'+nonce,auth.key)))
}

export function checkViewer(request:Request){
  const cookie=request.headers.get('cookie')?.split(';').map(s=>s.trim()).find(s=>s.startsWith(sessionName+'='))
  if(!configured())return Response.json({detail:'只读行情服务尚未配置'},{status:503,headers:noStore})
  if(!validSession(cookie?.slice(sessionName.length+1)))
    return Response.json({detail:'请重新登录'},{status:401,headers:noStore})
}
