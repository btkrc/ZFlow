import {NextRequest,NextResponse} from 'next/server'
import {sessionName,validSession,noStore} from './viewer'

export function proxy(request:NextRequest){
  const local=process.env.NEXT_PUBLIC_ZFLOW_READ_ONLY==='0'
  const login=request.nextUrl.pathname==='/login'
  const authenticated=local || validSession(request.cookies.get(sessionName)?.value)
  if(login===authenticated)
    return NextResponse.redirect(new URL(login?'/':'/login',request.url),{headers:noStore})
  return NextResponse.next({headers:noStore})
}

// API 在路由内独立验证，避免向数据请求返回登录页。
export const config={matcher:'/((?!api/|auth/|_next/static/|_next/image|favicon.ico).*)'}
