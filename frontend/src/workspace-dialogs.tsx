import { ArrowDownToLine, ExternalLink, ShieldCheck } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { api, json, messageOf } from './api'
import { ErrorNotice, Modal } from './components'
import { useResource } from './hooks'
import type { Folder, KnowledgeDocument, Profile, Tag, User } from './types'

export function DirectoryDialog({ kind, item, parent, folders, close, changed }: {
  kind: 'folder' | 'tag'; item?: Folder | Tag; parent: string | null; folders: Folder[];
  close: () => void; changed: (removedId?: string) => void
}) {
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  const isFolder = kind === 'folder'
  const title = isFolder ? '文件夹' : '标签'
  const routes = isFolder ? '/folders' : '/tags'
  const defaults = item && 'parent_id' in item ? item.parent_id : parent
  const byId = new Map(folders.map(folder => [folder.id, folder]))
  function ancestors(folder: Folder): Folder[] {
    const next = folder.parent_id ? byId.get(folder.parent_id) : undefined
    return next ? [...ancestors(next), folder] : [folder]
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    const payload = { name: data.get('name'), ...(isFolder ? { parent_id: data.get('parent_id') || null } : {}) }
    setPending(true)
    setError('')
    try {
      await json(routes + (item ? '/' + item.id : ''), item ? 'PUT' : 'POST', payload)
      changed()
      close()
    } catch (error) {
      setError(messageOf(error))
    } finally {
      setPending(false)
    }
  }

  async function remove() {
    if (!item) return
    const notes = isFolder ? '其中的文档将移至上一级目录。' : '该标签将从所有文档中移除。'
    if (!confirm('删除「' + item.name + '」？' + notes)) return
    setPending(true)
    setError('')
    try {
      await api(routes + '/' + item.id, { method: 'DELETE' })
      changed(item.id)
      close()
    } catch (error) {
      setError(messageOf(error))
    } finally {
      setPending(false)
    }
  }
  return <Modal title={(item ? '管理' : '新建') + title} close={close}>
    {error && <ErrorNotice message={error} />}
    <form className="form-stack" onSubmit={submit}>
      <label>{title}名称<input name="name" required maxLength={isFolder ? 100 : 48} defaultValue={item?.name} /></label>
      {isFolder && <label>上一级目录<select name="parent_id" defaultValue={defaults ?? ''}>
        <option value="">根目录</option>
        {folders.filter(folder => !ancestors(folder).some(value => value.id === item?.id)).map(folder =>
          <option key={folder.id} value={folder.id}>{ancestors(folder).map(value => value.name).join(' / ')}</option>)}
      </select></label>}
      <div className="button-row">
        <button className="button primary" disabled={pending}>{item ? '保存' : '创建'}</button>
        {item && <button type="button" className="button soft danger" disabled={pending} onClick={() => void remove()}>
          删除{title}</button>}
      </div>
    </form>
  </Modal>
}

export function NewDocument({ folderId, tags, close, created }: {
  folderId: string | null; tags: string[]; close: () => void; created: (doc: KnowledgeDocument) => void
}) {
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const title = new FormData(event.currentTarget).get('title')
    setPending(true)
    try {
      const doc = await json<KnowledgeDocument>('/documents', 'POST', { title, folder_id: folderId, tag_ids: tags })
      created(doc)
      close()
    } catch (error) {
      setError(messageOf(error))
    } finally {
      setPending(false)
    }
  }
  return <Modal title="新建文档" close={close}>
    {error && <ErrorNotice message={error} />}
    <form className="form-stack" onSubmit={submit}>
      <label>文档标题<input name="title" required maxLength={180} placeholder="为这篇笔记取个名字" /></label>
      <button className="button primary" disabled={pending}>{pending ? '正在创建…' : '创建文档'}</button>
    </form>
  </Modal>
}

export function Preferences({ user, folder, close, update, signedOut, logout, imported, notify }: {
  user: User; folder: string | null; close: () => void; update: (user: User) => void
  signedOut: () => void; logout: () => void; imported: (items: KnowledgeDocument[]) => void
  notify: (message: string) => void
}) {
  const [section, setSection] = useState('profile')
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const health = useResource<{ status: string; database: string }>(section === 'data' ? '/health' : null)

  async function saveProfile(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const fields = Object.fromEntries(new FormData(event.currentTarget)) as unknown as Profile
    setError('')
    setPending(true)
    try {
      const profile = await json<User>('/auth/me', 'PUT', { ...fields, autosave_seconds: Number(fields.autosave_seconds) })
      update(profile)
      notify('个人设置已保存')
    } catch (error) {
      setError(messageOf(error))
    } finally {
      setPending(false)
    }
  }

  async function changePassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const fields = Object.fromEntries(new FormData(event.currentTarget))
    if (fields.new_password !== fields.confirm_password) {
      setError('两次输入的新密码不一致。')
      return
    }
    setPending(true)
    setError('')
    try {
      await json('/auth/password', 'PUT', { current_password: fields.current_password, new_password: fields.new_password })
      signedOut()
      notify('密码已修改，请重新登录')
    } catch (error) {
      setError(messageOf(error))
    } finally {
      setPending(false)
    }
  }

  async function importFiles(files: File[]) {
    setPending(true)
    setError('')
    try {
      const data = new FormData()
      for (const file of files) data.append('files', file)
      if (folder) data.set('folder_id', folder)
      const items = await api<KnowledgeDocument[]>('/import/markdown', { method: 'POST', body: data })
      imported(items)
      close()
    } catch (error) {
      setError(messageOf(error))
    } finally {
      setPending(false)
    }
  }

  return <Modal title="设置" close={close}>
    <div className="segmented section-tabs" aria-label="设置分区">
      {[['profile', '个人与编辑器'], ['security', '账户安全'], ['data', '数据与状态']].map(([key, label]) =>
        <button key={key} aria-pressed={section === key} disabled={pending}
          onClick={() => { setSection(key); setError('') }}>{label}</button>)}
    </div>
    {error && <ErrorNotice message={error} />}
    {section === 'profile' && <form className="form-stack" onSubmit={saveProfile}>
      <label>用户名<input value={user.username} readOnly /></label>
      <label>显示名称<input name="display_name" defaultValue={user.display_name} maxLength={80} required /></label>
      <label>主题<select name="theme" defaultValue={user.theme}>
        <option value="system">跟随系统</option><option value="light">浅色</option><option value="dark">深色</option>
      </select></label>
      <label>默认编辑视图<select name="editor_layout" defaultValue={user.editor_layout}>
        <option value="split">编辑与预览</option><option value="write">编辑</option><option value="read">阅读</option>
      </select></label>
      <label>自动保存间隔（秒）<input type="number" name="autosave_seconds" required min={0} max={60}
        defaultValue={user.autosave_seconds} /><small>输入 0 关闭自动保存。</small></label>
      <button className="button primary" disabled={pending}>保存设置</button>
    </form>}
    {section === 'security' && <>
      <form className="form-stack" onSubmit={changePassword}>
        <p className="muted"><ShieldCheck size={15} />修改密码后，所有设备都需重新登录。</p>
        <label>当前密码<input name="current_password" type="password" required maxLength={256} autoComplete="current-password" /></label>
        <label>新密码<input name="new_password" type="password" required minLength={12} maxLength={256} autoComplete="new-password" /></label>
        <label>确认新密码<input name="confirm_password" type="password" required minLength={12} maxLength={256} autoComplete="new-password" /></label>
        <button className="button primary" disabled={pending}>修改密码</button>
      </form>
      <div className="separated"><button className="button soft" onClick={logout} disabled={pending}>退出登录</button></div>
    </>}
    {section === 'data' && <div className="form-stack">
      <label className="file-input">导入 Markdown
        <input type="file" accept=".md,.markdown" multiple disabled={pending} onChange={event => {
          const files = Array.from(event.target.files || [])
          event.target.value = ''
          if (files.length) void importFiles(files)
        }} />
        <small>每次最多 25 个 UTF-8 文件，导入到当前选中的目录。</small>
      </label>
      <a className="button soft" href="/api/export/knowledge"><ArrowDownToLine size={16} />导出知识库 ZIP</a>
      <div className="system-health">
        {health.error ? <ErrorNotice message={health.error} retry={health.retry} /> :
          <span><i className={health.data?.status === 'ok' ? 'health-ok' : ''} />
            {health.loading ? '正在检查系统状态…' : '服务与数据库运行正常'}</span>}
        <a className="text-button" href="/api/docs" target="_blank" rel="noreferrer">接口文档 <ExternalLink size={14} /></a>
      </div>
    </div>}
  </Modal>
}
