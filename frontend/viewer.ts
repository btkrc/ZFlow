import {timingSafeEqual} from 'node:crypto'

// 浏览器使用独立的访问密码，服务端令牌仅用于后端连接。
export function checkViewer(request:Request) {
  const password=process.env.ZFLOW_VIEW_PASSWORD
  const headers={'Cache-Control':'private, no-store'}
  if(!password || password.length<16)
    return Response.json({detail:'尚未配置站点访问密码'},{status:503,headers})
  const expected=Buffer.from('Basic '+Buffer.from('zflow:'+password).toString('base64'))
  const actual=Buffer.from(request.headers.get('authorization')??'')
  if(expected.length!==actual.length || !timingSafeEqual(expected,actual))
    return Response.json({detail:'请登录 ZFlow'},{status:401,headers:{
      ...headers,'WWW-Authenticate':'Basic realm="ZFlow", charset="UTF-8"'
    }})
}
