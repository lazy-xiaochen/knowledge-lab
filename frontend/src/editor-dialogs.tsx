import { ArrowUpRight, Link2 } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { ErrorNotice, Modal } from './components'
import { localDate, useDebounce, useResource } from './hooks'
import type { DocumentPage, Folder, KnowledgeDocument, Links, Tag, Version, VersionSummary } from './types'

export function Classification({ doc, folders, tags, close, apply }: {
  doc: KnowledgeDocument; folders: Folder[]; tags: Tag[]; close: () => void
  apply: (folder: string | null, tags: string[]) => Promise<boolean>
}) {
  const [selected, setSelected] = useState(doc.tag_ids)
  const [pending, setPending] = useState(false)
  const names = new Map(folders.map(folder => [folder.id, folder]))
  const path = (folder: Folder): string => {
    const parent = folder.parent_id ? names.get(folder.parent_id) : undefined
    return parent ? path(parent) + ' / ' + folder.name : folder.name
  }
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const folder = String(new FormData(event.currentTarget).get('folder') || '') || null
    setPending(true)
    if (await apply(folder, selected)) close()
    setPending(false)
  }
  return <Modal title="整理文档" close={close}>
    <form className="form-stack" onSubmit={submit}>
      <label>目录<select name="folder" defaultValue={doc.folder_id || ''}>
        <option value="">根目录</option>
        {folders.map(folder => <option key={folder.id} value={folder.id}>{path(folder)}</option>)}
      </select></label>
      <fieldset className="tag-options"><legend>标签</legend>
        {tags.length === 0 && <p className="muted">在侧栏创建标签后，可以在这里关联文档。</p>}
        {tags.map(tag => <label key={tag.id}><input type="checkbox" checked={selected.includes(tag.id)}
          disabled={selected.length >= 30 && !selected.includes(tag.id)}
          onChange={event => setSelected(event.target.checked ? [...selected, tag.id] : selected.filter(id => id !== tag.id))} />
          {tag.name}</label>)}
      </fieldset>
      <button className="button primary" disabled={pending}>保存分类</button>
    </form>
  </Modal>
}

export function References({ doc, close, open, insert }: {
  doc: KnowledgeDocument; close: () => void; open: (id: string) => void
  insert: (title: string, id: string) => void
}) {
  const [query, setQuery] = useState('')
  const [archived, setArchived] = useState(false)
  const settled = useDebounce(query, 250)
  const links = useResource<Links>('/documents/' + doc.id + '/links')
  const candidates = useResource<DocumentPage>('/documents?' + new URLSearchParams({
    q: settled, scope: archived ? 'archived' : 'active', page_size: '15',
  }).toString())
  return <Modal title="文档引用" wide close={close}>
    {links.error && <ErrorNotice message={links.error} retry={links.retry} />}
    {links.loading && <p role="status">正在读取关联…</p>}
    {links.data && <div className="two-columns">
      <section><h3>引用了</h3>
        {!links.data.outbound.length && <p className="muted">暂无引用</p>}
        {links.data.outbound.map(item => <button key={item.id} className="text-button resource-link"
          onClick={() => { close(); open(item.id) }}>{item.title}<ArrowUpRight size={14} /></button>)}
      </section>
      <section><h3>反向链接</h3>
        {!links.data.inbound.length && <p className="muted">暂无反向链接</p>}
        {links.data.inbound.map(item => <button key={item.id} className="text-button resource-link"
          onClick={() => { close(); open(item.id) }}>{item.title}<ArrowUpRight size={14} /></button>)}
      </section>
    </div>}
    <div className="form-stack separated">
      <label>插入文档引用<input type="search" placeholder="按标题或正文查找…" maxLength={120}
        value={query} onChange={event => setQuery(event.target.value)} /></label>
      <label className="checkbox-line"><input type="checkbox" checked={archived}
        onChange={event => setArchived(event.target.checked)} />在已归档文档中查找</label>
      {candidates.error && <ErrorNotice message={candidates.error} retry={candidates.retry} />}
      {candidates.loading && <p role="status">正在查找…</p>}
      {candidates.data && !candidates.data.items.some(item => item.id !== doc.id) &&
        <p className="muted">没有可引用的文档。</p>}
      <ul className="item-list">{candidates.data?.items.filter(item => item.id !== doc.id).map(item =>
        <li key={item.id}><button className="text-button item-title" onClick={() => insert(item.title, item.id)}>
          <Link2 size={16} />{item.title}</button></li>)}</ul>
    </div>
  </Modal>
}

export function HistoryPanel({ doc, close, restore }: {
  doc: KnowledgeDocument; close: () => void; restore: (revision: number) => Promise<boolean>
}) {
  const [historyPage, setHistoryPage] = useState<number[]>([])
  const [selected, setSelected] = useState<number>()
  const [pending, setPending] = useState(false)
  const base = '/documents/' + doc.id + '/versions'
  const before = historyPage.at(-1)
  const versions = useResource<VersionSummary[]>(base + (before ? '?before=' + before : ''))
  const details = useResource<Version>(selected ? base + '/' + selected : null)
  return <Modal title="文档历史" description="可预览历史内容。恢复会生成新的版本。" close={close} wide>
    {versions.error && <ErrorNotice message={versions.error} retry={versions.retry} />}
    {versions.loading && <p role="status">正在读取历史…</p>}
    <ul className="item-list">{versions.data?.map(version =>
      <li key={version.revision}><button className={'text-button item-title' + (selected === version.revision ? ' current' : '')}
        onClick={() => setSelected(version.revision)}>r{version.revision} · {version.title}
        <small>{localDate(version.created_at, true)}</small></button></li>)}</ul>
    {versions.data?.length === 0 && <p className="muted">没有更多版本。</p>}
    {(historyPage.length > 0 || versions.data?.length === 30) && <div className="pager">
      <button className="button soft" disabled={!historyPage.length} onClick={() => setHistoryPage(p => p.slice(0, -1))}>较新</button>
      <button className="button soft" disabled={versions.data?.length !== 30} onClick={() => {
        const last = versions.data?.at(-1)
        if (last) setHistoryPage(p => [...p, last.revision])
      }}>更早</button>
    </div>}
    {details.error && <ErrorNotice message={details.error} retry={details.retry} />}
    {details.loading && <p role="status">正在读取版本…</p>}
    {details.data && <section className="file-preview">
      <h3>{details.data.title}</h3>
      <pre className="text-preview">{details.data.body || '空文档'}</pre>
      {!doc.deleted_at && <button className="button primary" disabled={pending || details.data.revision === doc.revision}
        onClick={async () => {
          if (!details.data || !confirm('恢复这个历史版本？当前内容仍保留在历史记录。')) return
          setPending(true)
          if (await restore(details.data.revision)) close()
          setPending(false)
        }}>恢复为当前版本</button>}
    </section>}
  </Modal>
}
