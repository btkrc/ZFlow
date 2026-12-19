'use client'

import {useState,type FormEvent} from 'react'
import {Logo} from '../icons'

export default function Login(){
  const [message,setMessage]=useState('')
  const [busy,setBusy]=useState(false)
  async function submit(event:FormEvent<HTMLFormElement>){
    event.preventDefault()
    const form=event.currentTarget
    const field=form.elements.namedItem('password') as HTMLInputElement
    setBusy(true)
    setMessage('')
    try{
      const response=await fetch('/auth/login',{method:'POST',body:new URLSearchParams({password:field.value})})
      form.reset()
      if(response.ok){window.location.replace('/');return}
      const seconds=Number(response.headers.get('Retry-After'))
      setMessage(seconds?'尝试次数过多，请在 '+Math.ceil(seconds/60)+' 分钟后重试。':
        (await response.json()).detail)
    }catch{
      setMessage('暂时无法登录，请检查网络后重试。')
    }finally{setBusy(false)}
  }
  return <main className="app login">
    <form method="post" action="/auth/login" onSubmit={submit}>
      <Logo/>
      <h1>登录市场终端</h1>
      <label htmlFor="password">访问密码</label>
      <input id="password" type="password" name="password" autoComplete="current-password" required
        placeholder="请输入访问密码" aria-describedby="feedback"/>
      <p id="feedback" role="alert">{message}</p>
      <button disabled={busy}>{busy?'正在登录…':'登录'}</button>
      <small>此设备将保持登录 30 天，请勿在共享设备上使用。</small>
    </form>
  </main>
}
