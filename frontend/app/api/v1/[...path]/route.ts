import {checkViewer} from '../../../../viewer'

const endpoints=new Set(['system','products','public','terminal','replay','simulate','research'])
const headers={'Cache-Control':'private, no-store'}
const error=(status:number,detail:string)=>Response.json({detail},{status,headers})

export async function GET(request:Request,{params}:{params:Promise<{path:string[]}>}) {
  const denied=checkViewer(request)
  if(denied)return denied
  if(request.method!=='GET')return error(405,'仅支持 GET')
  const {path}=await params
  const allowed=path.length===1 && endpoints.has(path[0]) ||
    path.length===2 && path[0]==='orders' && /^[a-zA-Z0-9_-]{1,128}$/.test(path[1])
  if(!allowed)return error(404,'不支持该接口')

  const token=process.env.ZFLOW_WEB_TOKEN
  const origin=process.env.ZFLOW_API_ORIGIN
  if(!token || !origin || !/^https:\/\/[a-zA-Z0-9.-]+(:\d+)?\/?$/.test(origin))
    return error(503,'只读行情服务尚未配置')
  const timeout=AbortSignal.timeout(20000)
  try {
    const url=new URL('/api/v1/'+path.join('/'),origin)
    url.search=new URL(request.url).search
    // 不转发浏览器凭据、Cookie 和代理头，不跟随重定向。
    const result=await fetch(url,{
      headers:{Authorization:'Bearer '+token,Accept:'application/json'},
      redirect:'manual',cache:'no-store',signal:AbortSignal.any([request.signal,timeout])
    })
    if(result.status===429)return Response.json({detail:'查询过于频繁，请稍后再试'},{
      status:429,headers:{...headers,'Retry-After':result.headers.get('Retry-After')||'60'}
    })
    if(![200,400,404,422,503].includes(result.status) ||
       !result.headers.get('content-type')?.startsWith('application/json'))
      return error(502,'上游行情服务响应异常')
    return new Response(result.body,{status:result.status,headers:{...headers,'Content-Type':'application/json'}})
  } catch {
    return timeout.aborted ? error(504,'行情查询超时') : error(502,'无法连接行情服务')
  }
}
