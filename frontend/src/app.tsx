import {
  Activity, Archive, ArrowDownWideNarrow, BookOpen, ChevronDown, ChevronLeft, ChevronRight, FileText, Folder as FolderIcon,
  FolderClosed, FolderOpen, History, List, Menu, MoreHorizontal, Network, Plus, Search, Settings,
  Pin, SearchX, SlidersHorizontal, Star, Trash2, X, MessagesSquare,
} from 'lucide-react'
import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react'
import { api, ApiError, messageOf, SESSION_EXPIRED } from './api'
import { SignIn } from './auth'
import { Brand, ErrorNotice, Highlight, Modal, TagDot } from './components'
import { clearDrafts, hasDrafts } from './drafts'
import { localDate, useDebounce, useResource, useTheme } from './hooks'
import type { DocumentPage, Folder, KnowledgeDocument, Scope, Sort, Tag, User } from './types'
import { DirectoryDialog, NewDocument, Preferences } from './workspace-dialogs'

const Editor = lazy(() => import('./editor').then(module => ({ default: module.Editor })))
const GraphView = lazy(() => import('./insights').then(module => ({ default: module.GraphView })))
const StatsView = lazy(() => import('./insights').then(module => ({ default: module.StatsView })))
const Assistant = lazy(() => import('./assistant'))
const scopes = [
  ['active', '全部文档', BookOpen], ['favorite', '我的收藏', Star], ['recent', '最近阅读', History],
  ['archived', '已归档', Archive], ['trash', '回收站', Trash2],
] as const
type View = 'documents' | 'graph' | 'stats' | 'ai'
type Pane = 'nav' | 'list' | 'detail'
type CatalogDialog = { kind: 'folder' | 'tag'; item?: Folder | Tag }

function routeDocument() {
  return /^\/documents\/([a-f0-9-]{36})$/i.exec(location.pathname)?.[1] ?? null
}

function FolderTree({ folders, selected, choose, manage }: {
  folders: Folder[]; selected: string | null; choose: (id: string) => void; manage: (folder: Folder) => void
}) {
  const [collapsed, setCollapsed] = useState<string[]>([])
  const parents = new Map<string | null, Folder[]>()
  for (const folder of folders) {
    const siblings = parents.get(folder.parent_id) ?? []
    siblings.push(folder)
    parents.set(folder.parent_id, siblings)
  }
  function branch(parent: string | null) {
    return <ul className="folders">{parents.get(parent)?.map(folder => {
      const children = parents.has(folder.id)
      const expanded = !collapsed.includes(folder.id)
      const Icon = selected === folder.id ? FolderOpen : FolderClosed
      return <li key={folder.id}>
        <div className={'tree-row' + (selected === folder.id ? ' current' : '')}>
          {children ? <button className="icon-button tree-chevron" aria-label={(expanded ? '折叠 ' : '展开 ') + folder.name}
            aria-expanded={expanded} onClick={() => setCollapsed(expanded ? [...collapsed, folder.id] : collapsed.filter(id => id !== folder.id))}>
            {expanded ? <ChevronDown size={14} /> : <ChevronRight size={14} />}</button> : <span className="tree-spacer" />}
          <button className="folder-title" title={folder.name} onClick={() => choose(folder.id)}>
            <Icon size={16} /><span>{folder.name}</span></button>
          <button className="icon-button tree-manage" aria-label={'管理文件夹 ' + folder.name} title="管理文件夹"
            onClick={() => manage(folder)}><MoreHorizontal size={15} /></button>
        </div>
        {children && expanded && branch(folder.id)}
      </li>
    })}</ul>
  }
  return branch(null)
}

function Workspace({ user, update, onSignOut, notify }: {
  user: User; update: (user: User) => void; onSignOut: () => void; notify: (text: string) => void
}) {
  const [scope, setScope] = useState<Scope>('active')
  const [view, setView] = useState<View>('documents')
  const [folder, setFolder] = useState<string | null>(null)
  const [tags, setTags] = useState<string[]>([])
  const [query, setQuery] = useState('')
  const [sort, setSort] = useState<Sort>('relevance')
  const [page, setPage] = useState(1)
  const [id, setId] = useState(routeDocument)
  const [pane, setPane] = useState<Pane>(() => routeDocument() ? 'detail' : 'list')
  const [settings, setSettings] = useState(false)
  const [filters, setFilters] = useState(false)
  const [creating, setCreating] = useState(false)
  const [catalogDialog, setCatalogDialog] = useState<CatalogDialog>()
  const [revision, setRevision] = useState(0)
  const [catalogRevision, setCatalogRevision] = useState(0)
  const searchInput = useRef<HTMLInputElement>(null)
  const previousPane = useRef<Pane>('list')
  const debounced = useDebounce(query.trim(), 250)
  const settled = query.trim() ? debounced : ''
  const invalidate = useCallback(() => setRevision(value => value + 1), [])
  const folders = useResource<Folder[]>('/folders', catalogRevision)
  const labels = useResource<Tag[]>('/tags', catalogRevision)

  const effectiveSort = sort === 'relevance' && !settled ? (scope === 'recent' ? 'viewed' : 'edited') : sort
  const parameters = new URLSearchParams({ scope, sort: effectiveSort, q: settled, page: String(page) })
  if (folder) parameters.set('folder', folder)
  tags.forEach(value => parameters.append('tag', value))
  const documents = useResource<DocumentPage>(view === 'documents' ? '/documents?' + parameters.toString() : null, revision)
  const detail = useResource<KnowledgeDocument>(id ? '/documents/' + id : null)
  const visited = useRef<string | null>(null)

  useEffect(() => {
    function pop() {
      const current = routeDocument()
      setId(current)
      setView('documents')
      setPane(current ? 'detail' : 'list')
    }
    window.addEventListener('popstate', pop)
    return () => window.removeEventListener('popstate', pop)
  }, [])

  useEffect(() => {
    const item = detail.data
    if (!item || item.deleted_at || visited.current === item.id) return
    visited.current = item.id
    api('/documents/' + item.id + '/visit', { method: 'POST' }).then(invalidate, () => {
      // Opening a document still works if its recent-read update is temporarily unavailable.
    })
  }, [detail.data, invalidate])

  useEffect(() => {
    function shortcut(event: KeyboardEvent) {
      if (event.defaultPrevented || event.isComposing || document.querySelector('[role="dialog"]')) return
      if (event.key === 'Escape' && pane === 'nav') setPane(previousPane.current)
      if (event.key !== '/' || event.ctrlKey || event.altKey || event.metaKey ||
          (event.target instanceof HTMLElement && event.target.closest('input, textarea, select, [contenteditable]'))) return
      if (searchInput.current?.getClientRects().length) {
        event.preventDefault()
        searchInput.current.focus()
      }
    }
    window.addEventListener('keydown', shortcut)
    return () => window.removeEventListener('keydown', shortcut)
  }, [pane])

  function clearSearch() {
    setQuery('')
    setPage(1)
    searchInput.current?.focus()
  }

  function open(next: string) {
    if (routeDocument() !== next) history.pushState(null, '', '/documents/' + next)
    setId(next)
    setView('documents')
    setPane('detail')
  }

  function closeDocument() {
    if (routeDocument()) history.pushState(null, '', '/')
    setId(null)
    setPane('list')
  }

  function browse(next: Scope) {
    setView('documents')
    setScope(next)
    setFolder(null)
    setTags([])
    setQuery('')
    setSort('relevance')
    setPage(1)
    setPane('list')
  }

  function chooseFolder(next: string | null) {
    setView('documents')
    setFolder(next)
    setScope('active')
    setPage(1)
    setPane('list')
  }

  function chooseTag(tag: string) {
    setView('documents')
    setTags(list => list.includes(tag) ? list.filter(id => id !== tag) : [...list, tag].slice(0, 30))
    setPage(1)
    setPane('list')
  }

  function showInsight(next: View) {
    if (next === 'ai') closeDocument()
    setView(next)
    setPane('detail')
  }

  async function logout() {
    if (hasDrafts(user.id) && !confirm('退出登录会清除本标签页的未保存草稿。继续退出？')) return
    try {
      await api('/auth/logout', { method: 'POST' })
      clearDrafts(user.id)
      onSignOut()
      notify('已退出登录')
    } catch (error) {
      notify(messageOf(error))
    }
  }

  function catalogChanged(removedId?: string) {
    setCatalogRevision(n => n + 1)
    invalidate()
    if (removedId === folder) setFolder(null)
    if (removedId) setTags(ids => ids.filter(tag => tag !== removedId))
    notify('已保存目录和标签设置')
  }

  function created(doc: KnowledgeDocument) {
    setScope('active')
    setPage(1)
    setQuery('')
    invalidate()
    open(doc.id)
    notify('文档已创建')
  }

  const scopeName = scopes.find(entry => entry[0] === scope)?.[1] || '文档'
  const caption = folder === 'root' ? '根目录' : folders.data?.find(item => item.id === folder)?.name ?? scopeName
  const total = documents.data?.total ?? 0
  const pageCount = Math.max(1, Math.ceil(total / (documents.data?.page_size ?? 30)))
  const placeholders = scope === 'trash' ? '回收站中暂无文档。' : scope === 'favorite' ? '还没有收藏的文档。' :
    scope === 'recent' ? '打开文档后，会在这里保留最近阅读记录。' : scope === 'archived' ? '还没有归档的文档。' : '这个视图下还没有文档。'

  const brand = <button className="brand-button" aria-label="返回全部文档"
    onClick={() => { closeDocument(); browse('active') }}><Brand /></button>
  const account = <button className="account-button" aria-label="账户设置" onClick={() => setSettings(true)}>
    <span className="avatar">{Array.from(user.display_name)[0]}</span><span>{user.display_name}</span><Settings size={17} />
  </button>
  const searching = query.trim() !== settled || (documents.loading && !documents.data)
  return <div className="app-shell">
    <header className="topbar">
      {brand}
      <nav className="mobile-navigation" aria-label="移动端导航">
        <button className="icon-button" aria-label={pane === 'nav' ? '关闭导航' : '打开导航'} aria-expanded={pane === 'nav'}
          onClick={() => {
            if (pane === 'nav') setPane(previousPane.current)
            else { previousPane.current = pane; setPane('nav') }
          }}>{pane === 'nav' ? <X size={20} /> : <Menu size={20} />}</button>
        <button className="icon-button" aria-label="返回文档列表" aria-pressed={pane === 'list'}
          onClick={() => { setView('documents'); setPane('list') }}><List size={20} /></button>
        {id && <button className="icon-button" aria-label="打开当前文档" aria-pressed={pane === 'detail' && view === 'documents'}
          onClick={() => { setView('documents'); setPane('detail') }}><FileText size={19} /></button>}
      </nav>
      {account}
    </header>
    <main className={'workspace pane-' + pane + ' view-' + view}>
      <aside className="sidebar" aria-label="知识库导航">
        {brand}
        <button className="button primary new-document" onClick={() => setCreating(true)}><Plus size={17} /> 新建文档</button>
        <div className="sidebar-scroll">
          <div className="nav-group"><div className="section-label">知识库</div>
            {scopes.map(([key, label, Icon]) => <button key={key} className={'nav-row' +
              (scope === key && view === 'documents' && !folder ? ' current' : '')} onClick={() => browse(key)}>
              <Icon size={17} />{label}</button>)}
          </div>
          <div className="nav-group">
            <div className="section-label">文件夹<button className="icon-button" aria-label="新建文件夹" title="新建文件夹"
              onClick={() => setCatalogDialog({ kind: 'folder' })}><Plus size={16} /></button></div>
            {folders.error && <ErrorNotice message={folders.error} retry={folders.retry} />}
            {folders.loading && !folders.data && <p className="sidebar-empty" role="status">正在加载目录…</p>}
            <button className={'nav-row' + (folder === 'root' && view === 'documents' ? ' current' : '')}
              onClick={() => chooseFolder('root')}><FolderIcon size={16} />根目录</button>
            <FolderTree folders={folders.data ?? []} selected={view === 'documents' ? folder : null} choose={chooseFolder}
              manage={item => setCatalogDialog({ kind: 'folder', item })} />
          </div>
          <div className="nav-group">
            <div className="section-label">标签<button className="icon-button" aria-label="新建标签" title="新建标签"
              onClick={() => setCatalogDialog({ kind: 'tag' })}><Plus size={16} /></button></div>
            {labels.error && <ErrorNotice message={labels.error} retry={labels.retry} />}
            {labels.loading && !labels.data && <p className="sidebar-empty" role="status">正在加载标签…</p>}
            {labels.data?.length === 0 && <p className="sidebar-empty">还没有标签</p>}
            {labels.data?.map(item => <div className={'tree-row tag-row' + (tags.includes(item.id) ? ' current' : '')} key={item.id}>
              <button className="folder-title" aria-pressed={tags.includes(item.id)} onClick={() => chooseTag(item.id)}>
                <TagDot name={item.name} /><span>{item.name}</span></button>
              <button className="icon-button tree-manage" aria-label={'管理标签 ' + item.name} title="管理标签"
                onClick={() => setCatalogDialog({ kind: 'tag', item })}><MoreHorizontal size={15} /></button>
            </div>)}
          </div>
          <div className="nav-group nav-footer"><div className="section-label">工具</div>
            <button className={'nav-row' + (view === 'ai' ? ' current' : '')} onClick={() => showInsight('ai')}>
              <MessagesSquare size={17} />智能问答</button>
            <button className={'nav-row' + (view === 'graph' ? ' current' : '')} onClick={() => showInsight('graph')}>
              <Network size={17} />关系图谱</button>
            <button className={'nav-row' + (view === 'stats' ? ' current' : '')} onClick={() => showInsight('stats')}>
              <Activity size={17} />知识统计</button>
          </div>
        </div>
        {account}
      </aside>
      {view === 'documents' ? <>
        <section className="document-list" aria-label="文档列表">
          <header className="list-top">
            <div className="list-heading"><h1>{settled ? '搜索结果' : caption}</h1>
              <span role="status">{searching ? '正在查找…' : documents.error ? '读取失败' : total + ' 篇'}</span></div>
            <div className="search-field"><Search size={17} />
              <input ref={searchInput} type="search" aria-label="搜索文档" aria-keyshortcuts="/" placeholder="搜索标题或正文" maxLength={120}
                onKeyDown={event => { if (event.key === 'Escape' && !event.nativeEvent.isComposing) clearSearch() }}
                value={query} onChange={event => { setQuery(event.target.value); setPage(1) }} />
              {query ? <button className="icon-button" aria-label="清除搜索" onClick={clearSearch}><X size={16} /></button> : <kbd>/</kbd>}
            </div>
            {settled && <p className="search-scope">搜索范围 · {caption}</p>}
            <div className="list-options">
              <label htmlFor="document-sort"><ArrowDownWideNarrow size={15} /><span className="sr-only">排序方式</span></label>
              <select id="document-sort" value={sort} onChange={event => { setSort(event.target.value as Sort); setPage(1) }}>
                <option value="relevance">{settled ? '相关度优先' : scope === 'recent' ? '最近阅读' : '最近编辑'}</option>
                <option value="edited">按编辑时间</option><option value="viewed">按阅读时间</option>
                <option value="created">按创建时间</option><option value="title">按标题</option>
              </select>
              <button className="button soft compact" onClick={() => setFilters(true)}><SlidersHorizontal size={14} />
                筛选{tags.length ? ' ' + tags.length : ''}</button>
            </div>
            {tags.length > 0 && <div className="filter-chips">{labels.data?.filter(tag => tags.includes(tag.id)).map(tag =>
              <button key={tag.id} className="pill" onClick={() => chooseTag(tag.id)}>{tag.name}<X size={12} /></button>)}</div>}
          </header>
          {documents.error && <ErrorNotice message={documents.error} retry={documents.retry} />}
          {searching && <p className="list-empty">{query.trim() ? '正在查找匹配的文档…' : '正在读取文档…'}</p>}
          {!searching && documents.data?.items.length === 0 && <div className="list-empty" role="status">
            {settled ? <><SearchX size={30} /><strong>没有匹配的文档</strong>
              <p>试试更短的关键词，或检查搜索范围。</p>
              <button className="button soft" onClick={clearSearch}>清空关键词</button></> :
              <><FileText size={24} /><p>{tags.length ? '没有匹配的文档。' : placeholders}</p></>}
            {page > 1 && <button className="button soft" onClick={() => setPage(pageCount)}>返回有效页</button>}
            {scope === 'active' && !settled && page === 1 && <button className="text-button" onClick={() => setCreating(true)}>新建文档</button>}
          </div>}
          <ul className="document-items" aria-busy={searching}>{!searching && documents.data?.items.map(item => <li key={item.id}>
            <button className={'document-row' + (id === item.id ? ' selected' : '')} aria-current={id === item.id ? 'page' : undefined}
              onClick={() => open(item.id)}>
              <span className="document-row-title">
                <strong><Highlight text={item.title} query={settled} /></strong>
                {item.pinned && <Pin size={14} aria-label="已置顶" />}
                {item.favorite && <Star size={15} className="favorite-star" aria-label="已收藏" />}
              </span>
              {item.snippet && <span className="snippet"><Highlight text={item.snippet} query={settled} /></span>}
              <span className="document-row-meta">
                <time dateTime={(scope === 'recent' && item.last_viewed_at) || item.updated_at}>
                  {localDate((scope === 'recent' && item.last_viewed_at) || item.updated_at)}</time>
                {labels.data?.filter(tag => item.tag_ids.includes(tag.id)).slice(0, 2).map(tag =>
                  <small key={tag.id}><TagDot name={tag.name} />{tag.name}</small>)}
              </span>
            </button>
          </li>)}</ul>
          {(page > 1 || pageCount > 1) && <div className="pager list-pager">
            <button className="icon-button" aria-label="上一页" disabled={page <= 1} onClick={() => setPage(p => p - 1)}><ChevronLeft size={16} /></button>
            <span>{page} / {pageCount}</span>
            <button className="icon-button" aria-label="下一页" disabled={page >= pageCount} onClick={() => setPage(p => p + 1)}><ChevronRight size={16} /></button>
          </div>}
        </section>
        <section className="detail-pane" aria-label="文档详情">
          {detail.error && <ErrorNotice message={detail.error} retry={detail.retry} />}
          {detail.loading && !detail.data && <p className="pane-status" role="status">正在打开文档…</p>}
          {!id && <div className="workspace-empty"><span><BookOpen size={33} strokeWidth={1.4} /></span>
            <h2>打开一篇文档</h2><p>从列表选择已有内容，或用 Markdown 开始记录。</p>
            <button className="button primary" onClick={() => setCreating(true)}><Plus size={17} />新建文档</button></div>}
          {detail.data && <Suspense fallback={<p className="pane-status" role="status">正在加载编辑器…</p>}>
            <Editor key={detail.data.id} initial={detail.data} user={user} folders={folders.data ?? []} tags={labels.data ?? []}
              open={open} removed={closeDocument} invalidate={invalidate} notify={notify} />
          </Suspense>}
        </section>
      </> : <Suspense fallback={<p className="pane-status" role="status">正在加载视图…</p>}>
        {view === 'ai' ? <Assistant folders={folders.data ?? []} tags={labels.data ?? []}
          open={open} notify={notify} changed={invalidate} /> :
          view === 'graph' ? <GraphView open={open} /> : <StatsView open={open} />}
      </Suspense>}
    </main>
    {creating && <NewDocument folderId={folder === 'root' ? null : folder} tags={tags}
      close={() => setCreating(false)} created={created} />}
    {catalogDialog && <DirectoryDialog kind={catalogDialog.kind} item={catalogDialog.item}
      folders={folders.data ?? []} parent={folder === 'root' ? null : folder}
      close={() => setCatalogDialog(undefined)} changed={catalogChanged} />}
    {settings && <Preferences user={user} folder={folder === 'root' ? null : folder} close={() => setSettings(false)}
      update={update} signedOut={onSignOut} logout={() => void logout()} notify={notify} imported={items => {
        invalidate()
        if (items[0]) open(items[0].id)
        notify('已导入 ' + items.length + ' 篇文档')
      }} />}
    {filters && <Modal title="筛选文档" close={() => setFilters(false)}>
      <div className="form-stack">
        <label>目录<select value={folder ?? ''} onChange={event => { setFolder(event.target.value || null); setPage(1) }}>
          <option value="">全部目录</option><option value="root">根目录</option>
          {folders.data?.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
        </select></label>
        <fieldset className="tag-options"><legend>同时包含这些标签</legend>
          {labels.data?.length === 0 && <p className="muted">还没有标签。</p>}
          {labels.data?.map(item => <label key={item.id}><input type="checkbox" checked={tags.includes(item.id)}
            disabled={tags.length >= 30 && !tags.includes(item.id)} onChange={() => chooseTag(item.id)} />{item.name}</label>)}
        </fieldset>
        <div className="button-row"><button className="button primary" onClick={() => setFilters(false)}>完成</button>
          <button className="button soft" onClick={() => { setTags([]); setFolder(null); setPage(1) }}>清除筛选</button></div>
      </div>
    </Modal>}
  </div>
}

export function App() {
  const [user, setUser] = useState<User | null>()
  const [error, setError] = useState('')
  const [reload, setReload] = useState(0)
  const [expired, setExpired] = useState(false)
  const [toast, setToast] = useState('')
  const timer = useRef<number | undefined>(undefined)
  useTheme(user?.theme || 'system')

  useEffect(() => {
    const controller = new AbortController()
    api<User>('/auth/me', { signal: controller.signal }).then(
      value => { if (!controller.signal.aborted) setUser(value) },
      error => {
        if (controller.signal.aborted) return
        if (error instanceof ApiError && error.status === 401) setUser(null)
        else setError(messageOf(error))
      },
    )
    const sessionExpired = () => { setExpired(true); setUser(null) }
    window.addEventListener(SESSION_EXPIRED, sessionExpired)
    return () => {
      controller.abort()
      window.removeEventListener(SESSION_EXPIRED, sessionExpired)
    }
  }, [reload])

  const notify = useCallback((text: string) => {
    if (timer.current !== undefined) window.clearTimeout(timer.current)
    setToast(text)
    timer.current = window.setTimeout(() => setToast(''), 3800)
  }, [])

  return <>
    {error && <div className="start-message"><Brand /><ErrorNotice message={error}
      retry={() => { setError(''); setReload(value => value + 1) }} /></div>}
    {!error && user === undefined && <div className="start-message"><Brand /><p role="status">正在连接知识实验室…</p></div>}
    {user === null && <SignIn expired={expired} onLogin={value => { setExpired(false); setUser(value) }} />}
    {user && <Workspace key={user.id} user={user} update={setUser} onSignOut={() => {
      setExpired(false)
      setUser(null)
    }} notify={notify} />}
    {toast && <div className="toast" role="status">{toast}</div>}
  </>
}
