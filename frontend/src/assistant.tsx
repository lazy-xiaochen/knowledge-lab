import { BookOpen, ChevronDown, Copy, Database, History, MessagesSquare, Pencil, Plus, RotateCw, Send, Settings2, Square, Trash2 } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { api, attachmentUrl, json, messageOf, request } from './api'
import { ErrorNotice, Modal } from './components'
import { localDate, useDebounce, useResource } from './hooks'
import { Filters, KnowledgeIndex, params, privacy, type BaseProps, type Range, type Sources } from './knowledge-index'
import { Markdown } from './markdown'

type Chat = { id: string; title: string }
type Source = {
  title: string; filename: string; document: string; attachment: string; url: string; text: string
  page: number; section: string; position: number; revision: number; fetched_at: string; chunk: string
  quotes?: string[]
}
type Turn = {
  id?: string; question: string; answer: string; mode: string; evidence: Source[]
  timings?: { search_ms: number; generation_ms: number }
}
type Config = {
  llm: string; embed: string; rerank: string; top_k: number; threshold: number; timeout: number; context: number
}
type Selection = { range: Range; title: string; mode: string }

function ScopePicker({ folders, tags, initial, config, apply, close }: Pick<BaseProps, 'folders' | 'tags'> & {
  initial: Selection; config?: Config; apply: (next: Selection) => void; close: () => void
}) {
  const [range, setRange] = useState<Range>({ folder: initial.range.folder, tag: initial.range.tag })
  const [doc, setDoc] = useState<Chat | undefined>(initial.range.document ? { id: initial.range.document, title: initial.title } : undefined)
  const [mode, setMode] = useState(initial.mode)
  const [page, setPage] = useState(1)
  const [q, setQ] = useState('')
  const result = useResource<Sources>(params(range, useDebounce(q, 250), page))
  const title = [folders.find(f => f.id === range.folder)?.name, tags.find(t => t.id === range.tag)?.name].filter(Boolean).join(' · ')
  return <Modal title="知识范围" description="检索当前账号下已完成索引的资料。目录和标签取交集。" close={close}>
    <div className="ai-index">
      <div className="button-row"><Filters folders={folders} tags={tags} value={range} change={next => { setRange(next); setDoc(undefined); setPage(1) }} /></div>
      <input type="search" value={q} onChange={e => { setQ(e.target.value); setPage(1) }} maxLength={100} placeholder="在范围内查找单篇文档" />
      {result.error && <ErrorNotice message={result.error} retry={result.retry} />}
      <div className="ai-picker">
        <button className="nav-row" aria-pressed={!doc} onClick={() => setDoc(undefined)}>范围内全部文档</button>
        {result.data?.items.map(item => <button key={item.id} className="nav-row" disabled={item.status !== 'ready'}
          aria-pressed={doc?.id === item.id} onClick={() => setDoc(item)}>{item.title}{item.status !== 'ready' && ' · 索引未就绪'}</button>)}
      </div>
      {result.data && result.data.total > 30 && <div className="button-row">
        <button className="text-button" disabled={page === 1} onClick={() => setPage(page - 1)}>上一页</button>
        {page}
        <button className="text-button" disabled={page * 30 >= result.data.total} onClick={() => setPage(page + 1)}>下一页</button>
      </div>}
      <select aria-label="检索方式" value={mode} onChange={e => setMode(e.target.value)}>
        <option value="hybrid">{config?.embed ? '混合检索' : '自动 · 关键词检索'}</option>
        <option value="keyword">仅关键词</option>
        {config?.embed && <option value="vector">仅向量</option>}
        {config?.rerank && <option value="rerank">检索后重排序</option>}
      </select>
      <button className="button primary" onClick={() => apply({ mode, range: { ...range, document: doc?.id }, title: doc?.title || title || '全部已索引文档' })}>
        应用范围{doc ? ' · 单篇文档' : ''}</button>
    </div>
  </Modal>
}

function ModelSettings({ config, close }: { config?: Config; close: () => void }) {
  const [result, setResult] = useState('')
  const [busy, setBusy] = useState(false)
  return <Modal title="模型服务" close={close} description="系统级配置由部署者在服务端 .env 中维护，普通账户只能查看模型名称和测试连接。">
    <div className="ai-index">
      <p>回答 · {config?.llm || '未配置，显示原文摘录'}</p>
      <p>向量 · {config?.embed || '未配置，使用关键词检索'}</p>
      <p>重排 · {config?.rerank || '未启用'}</p>
      {config && <small>最多 {config.top_k} 块 · 余弦阈值 {config.threshold} · 上下文 {config.context} 字符 · 超时 {config.timeout} 秒</small>}
      <p className="muted">{privacy}</p>
      <button className="button primary" disabled={busy} onClick={async () => {
        setBusy(true)
        try {
          const data = await json<{ dimension?: number }>('/ai/test', 'POST', {})
          setResult('已配置接口连接成功' + (data.dimension ? ' · ' + data.dimension + ' 维' : ''))
        } catch (e) { setResult(messageOf(e)) } finally { setBusy(false) }
      }}>{busy ? '正在测试…' : '测试连接'}</button>
      <p role="status">{result}</p>
    </div>
  </Modal>
}

async function* readEvents(response: Response) {
  const reader = response.body?.pipeThrough(new TextDecoderStream()).getReader()
  if (!reader) throw new Error('浏览器不支持流式读取。')
  let text = ''
  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      const lines = (text + value).split('\n')
      text = lines.pop() ?? ''
      for (const line of lines) if (line) yield JSON.parse(line)
    }
  } finally { reader.releaseLock() }
}

export default function Assistant(props: BaseProps & { open: (id: string) => void }) {
  const { open, notify } = props
  const [dialog, setDialog] = useState<'index' | 'models' | 'scope' | 'history' | 'rename'>()
  const [id, setId] = useState('')
  const [title, setTitle] = useState('')
  const [question, setQuestion] = useState('')
  const [selection, setSelection] = useState<Selection>({ range: {}, title: '全部已索引文档', mode: 'hybrid' })
  const [revision, setRevision] = useState(0)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [current, setCurrent] = useState<Turn>()
  const [evidence, setEvidence] = useState<Source>()
  const config = useResource<Config>('/ai/config')
  const chats = useResource<Chat[]>('/ai/chats', revision)
  const history = useResource<Turn[]>(id ? '/ai/chats/' + id : null, revision)
  const selected = chats.data?.find(item => item.id === id)
  const stop = useRef<AbortController | null>(null)
  const messages = useRef<HTMLDivElement>(null)
  const close = () => setDialog(undefined)
  const changed = () => setRevision(v => v + 1)
  useEffect(() => () => stop.current?.abort(), [])
  useEffect(() => {
    const box = messages.current
    if (box) box.scrollTop = box.scrollHeight
  }, [current, history.data])
  function choose(next: string) {
    setError('')
    setId(next)
    setQuestion('')
    close()
  }
  async function create() {
    const chat = await json<Chat>('/ai/chats', 'POST', {})
    choose(chat.id)
    changed()
    return chat.id
  }
  async function manage(action: 'create' | 'delete' | 'rename') {
    if (action === 'delete' && !confirm('删除该会话及其问答和证据快照？')) return
    setBusy(true)
    try {
      if (action === 'create') await create()
      if (action === 'delete') {
        await api('/ai/chats/' + id, { method: 'DELETE' })
        choose('')
      }
      if (action === 'rename') await json('/ai/chats/' + id, 'PATCH', { title })
      changed()
      close()
    } catch (e) { notify(messageOf(e)) } finally { setBusy(false) }
  }
  async function send(retry?: Turn) {
    const text = (retry?.question ?? question).trim()
    if (!text || busy) return
    setError('')
    setBusy(true)
    const controller = new AbortController()
    stop.current = controller
    const draft: Turn = { question: text, answer: '', mode: config.data?.llm ? 'generated' : 'extract', evidence: [] }
    setCurrent(draft)
    try {
      const chat = id || await create()
      if (!retry) setQuestion('')
      const response = await request('/ai/chats/' + chat + '/ask', { method: 'POST', signal: controller.signal,
        body: JSON.stringify({ question: text, ...selection.range, mode: selection.mode, regenerate: retry?.id }) })
      for await (const event of readEvents(response)) {
        if (event.type === 'error') throw new Error(event.message)
        if (event.type === 'sources') setCurrent(t => t && { ...t, evidence: event.evidence })
        if (event.type === 'delta') setCurrent(t => t && { ...t, answer: [t.answer, event.text].filter(Boolean).join('\n\n') })
        if (event.type === 'done') { changed(); return }
      }
      throw new Error('连接中断，回答未确认保存。')
    } catch (e) {
      if (!retry) setQuestion(text)
      if (controller.signal.aborted) notify('已停止生成')
      else setError(messageOf(e))
    } finally {
      setBusy(false)
      setCurrent(undefined)
      stop.current = null
    }
  }
  const sidebar = <div className="ai-history">
    <button className="button soft" disabled={busy} onClick={() => void manage('create')}><Plus size={16} />新建会话</button>
    <div className="section-label">对话历史</div>
    {chats.error && <ErrorNotice message={chats.error} retry={chats.retry} />}
    {chats.data?.length === 0 && <small>还没有对话</small>}
    {chats.data?.map(chat => <button key={chat.id} disabled={busy} className={'nav-row' + (chat.id === id ? ' current' : '')}
      onClick={() => choose(chat.id)}><MessagesSquare size={15} /><span>{chat.title}</span></button>)}
  </div>
  const turns = current ? [...(history.data ?? []), current] : history.data ?? []
  return <section className="ai" aria-label="智能问答">
    {sidebar}
    <div className="ai-room">
      <header className="ai-top">
        <button className="icon-button ai-mobile" aria-label="对话历史" onClick={() => setDialog('history')}><History size={18} /></button>
        <h1>{selected?.title ?? '智能问答'}</h1>
        {selected && <>
          <button className="icon-button" disabled={busy} aria-label="重命名会话" onClick={() => { setTitle(selected.title); setDialog('rename') }}><Pencil size={15} /></button>
          <button className="icon-button" disabled={busy} aria-label="删除会话" onClick={() => void manage('delete')}><Trash2 size={16} /></button>
        </>}
        <button className="button soft compact" onClick={() => setDialog('index')}><Database size={15} />知识索引</button>
        <button className="icon-button" aria-label="模型服务" title="模型服务" onClick={() => setDialog('models')}><Settings2 size={18} /></button>
      </header>
      <div className="ai-messages" ref={messages}>
        {history.loading && !turns.length && <p role="status">正在读取对话…</p>}
        {history.error && <ErrorNotice message={history.error} retry={history.retry} />}
        {config.error && <ErrorNotice message={config.error} retry={config.retry} />}
        {!turns.length && !history.loading && <div className="ai-start">
          <BookOpen size={30} strokeWidth={1.6} /><h2>从你的资料中查找答案</h2>
          <p>选择已索引的笔记、附件或网页。提问后，点击编号即可核对原文。</p>
          <button className="text-button" onClick={() => setDialog('index')}><Plus size={16} />添加知识来源</button>
        </div>}
        {turns.map((turn, i) => <div className="ai-turn" key={turn.id || 'current'}>
          <h3>{turn.question}</h3>
          {!turn.answer ? <p role="status">{turn.evidence.length ? '正在生成并校验引用…' : '正在查找相关资料…'}</p> :
            turn.mode === 'extract' && turn.evidence.length ? turn.evidence.map((source, n) =>
              <div className="ai-excerpt" key={source.chunk}>
                <button className="ai-cite" onClick={() => setEvidence(source)}>[{n + 1}]</button>
                <Markdown excerpt body={source.text} open={open} />
              </div>) :
              <Markdown body={turn.answer} open={open} cite={n => setEvidence(turn.evidence[n - 1])} />}
          {turn.evidence.length > 0 && <div className="ai-refs">
            {turn.evidence.map((source, n) => (turn.mode === 'extract' || turn.answer.includes('[' + (n + 1) + ']')) && <button className="text-button" key={source.chunk}
              onClick={() => setEvidence(source)}>[{n + 1}] {source.filename || source.title}{source.page ? ' · 第 ' + source.page + ' 页' : ''}</button>)}
          </div>}
          {turn.id && <div className="button-row">
            <button className="text-button" onClick={async () => {
              try { await navigator.clipboard.writeText(turn.answer); notify('已复制回答') }
              catch { notify('复制失败，请手动选择文本') }
            }}><Copy size={14} />复制</button>
            {i === turns.length - 1 && <button className="text-button" disabled={busy} onClick={() => void send(turn)}><RotateCw size={14} />重新生成</button>}
            {turn.timings && <small>{turn.mode === 'extract' ? '原文摘录' : turn.mode === 'refused' ? '依据不足' : '模型回答'} · 检索 {Math.round(turn.timings.search_ms)} ms</small>}
          </div>}
        </div>)}
      </div>
      <div className="ai-bottom">
        {error && <ErrorNotice message={error} />}
        <div className="ai-composer">
          <textarea placeholder="输入问题，Shift + Enter 换行" aria-label="提问" value={question} rows={2} maxLength={1500}
            onChange={event => setQuestion(event.target.value)} disabled={busy}
            onKeyDown={e => {
              if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void send() }
            }} />
          <div className="button-row">
            <button className="button soft compact" disabled={busy} onClick={() => setDialog('scope')}><BookOpen size={15} />
              <span>{selection.title}</span><ChevronDown size={14} /></button>
            {busy ? <button className="button soft" onClick={() => stop.current?.abort()}><Square size={14} />停止生成</button> :
              <button className="button primary" disabled={!question.trim() || history.loading} onClick={() => void send()}><Send size={15} />发送</button>}
          </div>
        </div>
        <small>{!config.data?.llm && '未配置生成模型，显示原文摘录。'}{privacy}</small>
      </div>
    </div>
    {dialog === 'index' && <KnowledgeIndex {...props} close={close} />}
    {dialog === 'history' && <Modal title="对话历史" close={close}>{sidebar}</Modal>}
    {dialog === 'models' && <ModelSettings config={config.data} close={close} />}
    {dialog === 'scope' && <ScopePicker {...props} initial={selection} config={config.data} close={close} apply={next => { setSelection(next); close() }} />}
    {dialog === 'rename' && <Modal title="重命名会话" close={close}>
      <form className="form-stack" onSubmit={event => { event.preventDefault(); void manage('rename') }}>
        <label>会话名称<input required value={title} maxLength={100} onChange={e => setTitle(e.target.value)} /></label>
        <button className="button primary" disabled={busy || !title.trim()}>保存名称</button>
      </form>
    </Modal>}
    {evidence && <Modal wide title={evidence.filename || evidence.title} close={() => setEvidence(undefined)}
      description={'回答时的证据快照 · 文档 r' + evidence.revision + ' · 第 ' + evidence.position + ' 块' + (evidence.page ? ' · 第 ' + evidence.page + ' 页' : '')}>
      {evidence.section && <h3>{evidence.section}</h3>}
      {evidence.quotes?.map(quote => <p key={quote} className="ai-match"><mark>{quote}</mark></p>)}
      <p className="ai-quote">{evidence.text}</p>
      <div className="button-row">
        <button className="button soft" onClick={() => open(evidence.document)}>打开文档</button>
        {evidence.attachment && <a href={attachmentUrl(evidence.attachment)}>下载原附件</a>}
        {evidence.url && <a href={evidence.url} target="_blank" rel="noreferrer">网页原文 · {localDate(evidence.fetched_at, true)}</a>}
      </div>
    </Modal>}
  </section>
}
