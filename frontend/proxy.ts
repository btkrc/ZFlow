import {checkViewer} from './viewer'

export function proxy(request:Request) {
  if(process.env.NEXT_PUBLIC_ZFLOW_READ_ONLY==='1') return checkViewer(request)
}

export const config={matcher:'/'}
