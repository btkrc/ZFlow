import {cookies} from 'next/headers'
import {redirect} from 'next/navigation'
import {sessionName,validSession} from '../viewer'
import Dashboard from './dashboard'

export default async function Page(){
  if(process.env.NEXT_PUBLIC_ZFLOW_READ_ONLY==='1'){
    const value=(await cookies()).get(sessionName)?.value
    if(!validSession(value))redirect('/login')
  }
  return <Dashboard/>
}
