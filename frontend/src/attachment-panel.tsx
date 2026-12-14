import { ArrowDownToLine, File, Trash2 } from 'lucide-react'
import { lazy, Suspense, useEffect, useState } from 'react'
import { api, attachmentUrl, messageOf } from './api'
import { ErrorNotice, Modal } from './components'
import { byteLabel, useResource } from './hooks'
import type { Attachment } from './types'

const PdfPreview = lazy(() => import('./pdf-preview'))

function AttachmentContent({ item }: { item: Attachment }) {
  const [text, setText] = useState('')
  const [loaded, setLoaded] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => {
    if (item.mime !== 'text/plain') return
    const controller = new AbortController()
    fetch(attachmentUrl(item.id), { signal: controller.signal })
      .then(async response => {
        if (!response.ok) throw new Error('无法读取附件。会话可能已过期。')
        const blob = await response.blob()
        const excerpt = await blob.slice(0, 262144).text()
        if (!controller.signal.aborted) {
          setText(excerpt + (blob.size > 262144 ? '\n\n仅预览前 256 KB。' : ''))
          setLoaded(true)
        }
      })
      .catch(error => { if (!controller.signal.aborted) setError(messageOf(error)) })
    return () => controller.abort()
  }, [item.id, item.mime])
  if (item.mime === 'application/octet-stream') return <a href={attachmentUrl(item.id)}>下载 DOCX 查看原文</a>
  if (item.mime === 'application/pdf') return <Suspense fallback={<p role="status">正在加载 PDF 预览…</p>}>
    <PdfPreview url={attachmentUrl(item.id)} />
  </Suspense>
  if (item.mime.startsWith('image/')) return <img className="attachment-image"
    src={attachmentUrl(item.id, true)} alt={item.name} />
  if (error) return <ErrorNotice message={error} />
  return loaded ? <pre className="text-preview">{text}</pre> : <p role="status">正在读取文本…</p>
}

export function AttachmentPanel({ id, readOnly, insert, close, notify }: {
  id: string; readOnly: boolean; insert: (item: Attachment) => void; close: () => void; notify: (text: string) => void
}) {
  const [revision, setRevision] = useState(0)
  const info = useResource<{ upload_max_bytes: number }>('/auth/config')
  const items = useResource<Attachment[]>('/documents/' + id + '/attachments', revision)
  const [selected, setSelected] = useState<Attachment>()
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  async function upload(file: File) {
    setPending(true)
    setError('')
    try {
      if (info.data && file.size > info.data.upload_max_bytes) throw new Error('文件超过上传大小限制。')
      const form = new FormData()
      form.set('file', file)
      await api<Attachment>('/documents/' + id + '/attachments', { method: 'POST', body: form })
      setRevision(n => n + 1)
      notify('附件已上传')
    } catch (error) {
      setError(messageOf(error))
    } finally {
      setPending(false)
    }
  }
  async function remove(item: Attachment) {
    if (!confirm('删除附件「' + item.name + '」？正文中的引用会保留。')) return
    setPending(true)
    setError('')
    try {
      await api('/attachments/' + item.id, { method: 'DELETE' })
      if (selected?.id === item.id) setSelected(undefined)
      setRevision(n => n + 1)
      notify('附件已删除')
    } catch (error) {
      setError(messageOf(error))
    } finally {
      setPending(false)
    }
  }
  return <Modal title="文档附件" wide close={close}>
    {items.error && <ErrorNotice message={items.error} retry={items.retry} />}
    {error && <ErrorNotice message={error} />}
    {!readOnly && <label className="file-input">上传文件
      <input type="file" disabled={pending} accept=".png,.jpg,.jpeg,.webp,.gif,.pdf,.txt,.md,.markdown,.csv,.log,.docx,.htm,.html"
        onChange={event => {
          const file = event.target.files?.[0]
          event.target.value = ''
          if (file) void upload(file)
        }} />
      {info.data && <small>单个文件最多 {byteLabel(info.data.upload_max_bytes)}</small>}
    </label>}
    {items.loading && <p role="status">正在读取附件…</p>}
    {items.data?.length === 0 && <p className="muted">这篇文档还没有附件。</p>}
    <ul className="item-list">{items.data?.map(item => <li key={item.id}>
      <button className="text-button item-title" onClick={() => setSelected(item)}>
        <File size={15} /> {item.name} <small>{byteLabel(item.size)}</small>
      </button>
      {!readOnly && <button className="button soft" onClick={() => insert(item)}>插入引用</button>}
      <a className="icon-button" href={attachmentUrl(item.id)} title="下载" aria-label={'下载 ' + item.name}><ArrowDownToLine size={16} /></a>
      {!readOnly && <button className="icon-button" disabled={pending} onClick={() => void remove(item)}
        title="删除" aria-label={'删除 ' + item.name}><Trash2 size={16} /></button>}
    </li>)}</ul>
    {selected && <section className="file-preview"><h3>{selected.name}</h3>
      <AttachmentContent key={selected.id} item={selected} /></section>}
  </Modal>
}
