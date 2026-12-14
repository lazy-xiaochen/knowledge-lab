import { Database, Globe, Search } from 'lucide-react'
import { useEffect, useState } from 'react'
import { json, messageOf } from './api'
import { ErrorNotice, Modal } from './components'
import { localDate, useDebounce, useResource } from './hooks'
import type { Folder, Tag } from './types'
import './assistant.css'

export type BaseProps = { folders: Folder[]; tags: Tag[]; changed: () => void; notify: (value: string) => void }
export type Range = { folder?: string; tag?: string; document?: string }
const states = { off: '未加入', pending: '排队中', running: '索引中', failed: '失败', ready: '已索引', stale: '需重建' }
type Source = {
  id: string; title: string; url: string | null; status: keyof typeof states; error?: string
  count: number; progress: number; indexed_at: string; fetched_at: string; dimension: number
}
export type Sources = {
  items: Source[]; total: number; ready: number; pending: number; chunks: number; failed: number; stale: number
}
type Props = BaseProps & { id?: string }
export const privacy = '如使用远程模型，文档片段、问题和最近对话可能发送至第三方。请确认资料适合分享。'

export function IndexButton(props: Props) {
  const [visible, setVisible] = useState(false)
  return <>
    <button className="text-button" onClick={() => setVisible(true)}><Database size={13} />智能索引</button>
    {visible && <KnowledgeIndex {...props} close={() => setVisible(false)} />}
  </>
}

export function Filters({ folders, tags, value, change }: Pick<BaseProps, 'folders' | 'tags'> & {
  value: Range; change: (next: Range) => void
}) {
  return <>
    <select aria-label="知识目录" value={value.folder ?? ''} onChange={e => change({ ...value, folder: e.target.value || undefined, document: undefined })}>
      <option value="">全部目录</option>
      {folders.map(f => <option key={f.id} value={f.id}>{f.name}</option>)}
    </select>
    <select aria-label="知识标签" value={value.tag ?? ''} onChange={e => change({ ...value, tag: e.target.value || undefined, document: undefined })}>
      <option value="">全部标签</option>
      {tags.map(t => <option key={t.id} value={t.id}>{t.name}</option>)}
    </select>
  </>
}

export function params(value: Range, q: string, page: number) {
  const search = new URLSearchParams({ q, page: String(page) })
  for (const [key, id] of Object.entries(value)) if (id) search.set(key, id)
  return '/ai/sources?' + search
}

export function KnowledgeIndex({ id, folders, tags, changed, notify, close }: Props & { close: () => void }) {
  const [range, setRange] = useState<Range>({ document: id })
  const [page, setPage] = useState(1)
  const [url, setUrl] = useState('')
  const [query, setQuery] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [revision, setRevision] = useState(0)
  const result = useResource<Sources>(params(range, useDebounce(query, 250), page), revision)
  const data = result.data
  useEffect(() => {
    if (!data?.pending) return
    const timer = setInterval(() => setRevision(n => n + 1), 2000)
    return () => clearInterval(timer)
  }, [data?.pending])

  async function run(operation: () => Promise<string>) {
    setBusy(true)
    setError('')
    try {
      notify(await operation())
      setRevision(n => n + 1)
      changed()
    } catch (e) { setError(messageOf(e)) } finally { setBusy(false) }
  }
  function index(action: string, doc?: string) {
    if (!doc && !confirm('将对所选目录和标签范围内的 ' + data?.total + ' 篇文档执行批量操作，包含归档文档。继续？')) return
    void run(async () => {
      const result = await json<{ changed: number; more: boolean }>('/ai/sources', 'POST',
        { action, ...(!doc ? { ...range, all_documents: true } : { document: doc }) })
      return (action === 'remove' ? '已移出 ' : '已安排索引 ') + result.changed + ' 篇' + (result.more ? '，请再次补充下一批' : '')
    })
  }

  return <Modal title="知识索引" description={'加入后自动同步已保存的正文和文本附件。' + privacy} wide={!id} close={close}>
    <div className="ai-index">
      {!id && <>
        <form className="button-row" onSubmit={e => {
          e.preventDefault()
          void run(async () => {
            const item = await json<{ title: string }>('/ai/web', 'POST', { url, folder: range.folder })
            setUrl('')
            setQuery('')
            setRange({ folder: range.folder })
            setPage(1)
            return '已导入并安排索引 · ' + item.title
          })
        }}>
          <input type="url" required value={url} onChange={e => setUrl(e.target.value)} placeholder="公开网页地址 · 导入到所选目录" aria-label="公开网页地址" maxLength={1800} />
          <button className="button primary" disabled={busy}><Globe size={15} />导入网页</button>
        </form>
        <div className="button-row"><Search size={16} />
          <input type="search" placeholder="查找文档" maxLength={100} value={query} onChange={e => { setQuery(e.target.value); setPage(1) }} />
          <Filters folders={folders} tags={tags} value={range} change={next => { setRange(next); setPage(1) }} />
        </div>
        {data && <div className="button-row">
          <strong>{data.ready} / {data.total} 已索引</strong>
          <small>{data.chunks} 块 · {data.pending} 待处理 · {data.failed} 失败 · {data.stale} 需重建</small>
          {!query && <><button className="button soft compact" disabled={busy || !data.total} onClick={() => index('add')}>批量补充</button>
            <button className="text-button" disabled={busy || !data.total} onClick={() => index('rebuild')}>重建已加入</button></>}
        </div>}
      </>}
      {error && <ErrorNotice message={error} />}
      {result.error && <ErrorNotice message={result.error} retry={result.retry} />}
      {(busy || (!data && result.loading)) && <p role="status">正在处理…</p>}
      {data?.total === 0 && <p className="muted">没有符合条件的文档。</p>}
      <ul>{data?.items.map(item => <li key={item.id}>
        <div><strong>{item.title}</strong>
          <small>{states[item.status]}{item.status === 'ready' && ' · ' + item.count + ' 块'}
            {item.status === 'running' && ' · ' + item.progress + '%'}
            {item.dimension > 0 && ' · ' + item.dimension + ' 维'}
            {item.indexed_at && ' · 更新于 ' + localDate(item.indexed_at, true)}</small>
          {item.url && <small><a href={item.url} target="_blank" rel="noreferrer">网页原文</a> · 采集于 {localDate(item.fetched_at, true)}</small>}
          {item.status === 'stale' && <small className="danger">模型或分块配置已变化，请重建。</small>}
          {item.error && <small className="danger">{item.error}</small>}
        </div>
        <div className="button-row">
          {item.url && !id && <button className="text-button" disabled={busy} onClick={() => void run(async () => {
            await json('/ai/web/' + item.id, 'POST', {})
            return '网页已刷新'
          })}>刷新网页</button>}
          {item.status === 'off' ? <button className="button soft compact" disabled={busy} onClick={() => index('add', item.id)}>加入智能知识库</button> : <>
            <button className="text-button" disabled={busy || ['pending', 'running'].includes(item.status)} onClick={() => index('rebuild', item.id)}>
              {item.status === 'failed' ? '重试' : '重新索引'}</button>
            <button className="text-button" disabled={busy} onClick={() => index('remove', item.id)}>移出</button></>}
        </div>
      </li>)}</ul>
      {data && data.total > 30 && <div className="pager">
        <button className="button soft" disabled={page === 1} onClick={() => setPage(page - 1)}>上一页</button>
        {page} / {Math.ceil(data.total / 30)}
        <button className="button soft" disabled={page * 30 >= data.total} onClick={() => setPage(page + 1)}>下一页</button>
      </div>}
    </div>
  </Modal>
}
