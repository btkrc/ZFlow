import {NextResponse} from 'next/server'
import {configured,cookieOptions,issueSession,lifetime,noStore,sessionName} from '../../../viewer'

// 仅保存十分钟内的失败记录。实例总预算同时限制记录数量。
const failures=new Map<string,number[]>()
const windowMs=600000
function retryAfter(ip:string,now:number){
  let count=0,first=now
  for(const [key,times] of failures){
    while(times.length && times[0]<=now-windowMs)times.shift()
    if(!times.length){failures.delete(key);continue}
    first=Math.min(first,times[0])
    count+=times.length
  }
  const own=failures.get(ip)
  const blocked=own && own.length>=5 ? own[0] : count>=50 ? first : undefined
  return blocked===undefined?0:Math.ceil((blocked+windowMs-now)/1000)
}
const error=(status:number,detail:string)=>Response.json({detail},{status,headers:noStore})

export async function POST(request:Request,{params}:{params:Promise<{action:string}>}){
  if(process.env.NEXT_PUBLIC_ZFLOW_READ_ONLY!=='1')return error(404,'本机模式未启用登录')
  const origin=request.headers.get('origin')
  if(!origin || origin!=='https://'+request.headers.get('host') ||
      (request.headers.get('sec-fetch-site')??'same-origin')!=='same-origin')
    return error(403,'请从本站提交')
  const {action}=await params
  if(action==='logout'){
    const response=new NextResponse(null,{status:303,headers:{...noStore,Location:'/login'}})
    response.cookies.set(sessionName,'',{...cookieOptions,maxAge:0})
    return response
  }
  if(action!=='login')return error(404,'未知请求')
  if(!configured())return error(503,'站点尚未配置访问凭据')
  if(request.headers.get('content-type')?.split(';')[0]!=='application/x-www-form-urlencoded')
    return error(415,'表单格式不正确')
  // HTTP/2 请求不一定携带 Content-Length，按实际字节限制表单大小。
  const reader=request.body?.getReader()
  if(!reader)return error(400,'请输入密码')
  const data=Buffer.alloc(8192)
  let length=0
  for(;;){
    const {value,done}=await reader.read()
    if(done)break
    if(length+value.length>data.length){
      await reader.cancel()
      return error(413,'请检查密码长度')
    }
    data.set(value,length)
    length+=value.length
  }
  const ip=(process.env.VERCEL && request.headers.get('x-vercel-forwarded-for')?.split(',')[0].trim()) || 'local'
  const input=new URLSearchParams(data.toString('utf8',0,length)).get('password')??''
  const now=Date.now()
  const retry=retryAfter(ip,now)
  if(retry)return Response.json({detail:'尝试次数过多，请稍后再试'},{
    status:429,headers:{...noStore,'Retry-After':String(retry)}
  })
  const session=issueSession(input)
  if(!session){
    failures.set(ip,[...(failures.get(ip)??[]),now])
    return error(401,'访问密码不正确')
  }
  failures.delete(ip)
  const response=NextResponse.json({ok:true},{headers:noStore})
  response.cookies.set(sessionName,session,{...cookieOptions,maxAge:lifetime})
  return response
}
