import { ArrowRight, BookOpen, LockKeyhole } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { json, messageOf } from './api'
import { Brand, ErrorNotice } from './components'
import { useResource } from './hooks'
import type { SettingsInfo, User } from './types'

export function SignIn({ onLogin, expired }: { onLogin: (user: User) => void; expired: boolean }) {
  const config = useResource<SettingsInfo>('/auth/config')
  const [register, setRegister] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError('')
    const fields = Object.fromEntries(new FormData(event.currentTarget))
    try {
      onLogin(await json<User>(register ? '/auth/register' : '/auth/login', 'POST', fields))
    } catch (error) {
      setError(messageOf(error))
    } finally {
      setBusy(false)
    }
  }
  return <main className="sign-in">
    <section className="auth-story">
      <Brand />
      <div className="auth-story-content">
        <BookOpen size={40} strokeWidth={1.35} />
        <h1>把读过、想过、<br />写过的留在一起。</h1>
        <p>用 Markdown 整理知识，在文档之间建立引用，并随时导出自己的资料。</p>
      </div>
      <p className="auth-footnote"><LockKeyhole size={15} /> 私人知识库</p>
    </section>
    <section className="auth-entry">
      <form className="auth-form" onSubmit={submit} key={String(register)}>
        <span className="auth-mobile-brand"><Brand /></span>
        <h2>{register ? '创建账户' : '登录工作台'}</h2>
        {expired && <p role="status" className="notice">会话已过期。使用原账号登录后可以继续编辑本标签页的草稿。</p>}
        {config.error && <ErrorNotice message={config.error} retry={config.retry} />}
        {error && <ErrorNotice message={error} />}
        <label>用户名<input name="username" required autoComplete="username" minLength={3} maxLength={32}
          pattern="[A-Za-z0-9][A-Za-z0-9_.\x2D]{2,31}" placeholder="例如 lin.notes" /></label>
        {register && <label>显示名称<input name="display_name" required maxLength={80} autoComplete="nickname" /></label>}
        <label>密码<input name="password" type="password" required maxLength={256}
          minLength={register ? 12 : 1} autoComplete={register ? 'new-password' : 'current-password'}
          placeholder={register ? '至少 12 个字符' : '输入密码'} /></label>
        <button disabled={busy} className="button primary">{busy ? '正在处理…' : register ? '注册' : '登录'}<ArrowRight size={17} /></button>
        {(register || config.data?.registration_open) && <button type="button" className="text-button"
          onClick={() => { setRegister(!register); setError('') }}>
          {register ? '已有账户？登录' : '还没有账户？注册'}
        </button>}
      </form>
    </section>
  </main>
}
