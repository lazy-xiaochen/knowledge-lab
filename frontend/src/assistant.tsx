import { BookOpen, BrainCircuit, ChevronDown, Copy, Database, Globe, History, MessagesSquare, Pencil, Play, Plus, RotateCw, Send, Settings2, Square, Trash2 } from 'lucide-react'
import { memo, useEffect, useRef, useState } from 'react'
import { api, attachmentUrl, json, messageOf, request } from './api'
import { ErrorNotice, Modal } from './components'
import { localDate, useDebounce, useResource } from './hooks'
import { Filters, KnowledgeIndex, params, privacy, type BaseProps, type Range, type Sources } from './knowledge-index'
import { Markdown as MarkdownRenderer } from './markdown'

const Markdown = memo(MarkdownRenderer)

type Chat = { id: string; title: string }
type Source = {
  title: string; filename: string; document: string; attachment: string; url: string; text: string
  page: number; section: string; position: number; revision: number; fetched_at: string; chunk: string
  kind?: 'web'; quotes?: string[]
}
const reasons = { length: '达到本次输出上限', timeout: '模型响应超时', network: '模型连接中断', capacity: '本条回答已达总长度上限，请另起问题' }
type Turn = {
  id?: string; question: string; answer: string; mode: string; evidence: Source[]
  scope?: { web_query?: string }; continuing?: boolean
  timings?: { search_ms: number; generation_ms: number; incomplete?: keyof typeof reasons }
}
type Config = {
  llm: string; embed: string; rerank: string; top_k: number; threshold: number; timeout: number; context: number
  chat_tokens: number; reason_tokens: number; knowledge_tokens: number; reason_timeout: number; web_search: boolean
}
type Selection = { range: Range; title: string; mode: string }
const modes = {
  chat: { name: '日常对话', icon: MessagesSquare, hint: '聊聊近况，或问一个问题' },
  reason: { name: '分析推理', icon: BrainCircuit, hint: '描述问题、条件和你想解决的目标' },
  knowledge: { name: '知识库', icon: BookOpen, hint: '根据所选资料提问，Shift + Enter 换行' },
}
type Mode = keyof typeof modes
const turnMode = (turn: Turn): Mode => turn.mode === 'chat' || turn.mode === 'reason' ? turn.mode : 'knowledge'

function TurnDetails({ turn }: { turn: Turn }) {
  const mode = turnMode(turn)
  if (!turn.timings) return null
  if (turn.scope?.web_query) {
    const count = turn.evidence.filter(item => item.kind === 'web').length
    return <small>{modes[mode].name} · 联网搜索 · {count ? count + ' 条网页摘要' : '未找到网页摘要'}</small>
  }
  if (mode !== 'knowledge') return <small>{modes[mode].name} · 未检索知识库</small>
  const label = turn.mode === 'extract' ? '原文摘录' : turn.mode === 'refused' ? '依据不足' : '知识库回答'
  return <small>{label} · 检索 {Math.round(turn.timings.search_ms)} ms</small>
}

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
      <p>联网搜索 · {config?.web_search ? 'DeepSeek，按次开启，搜索可能另行计费' : '不可用。需部署者允许并配置 DeepSeek 官方地址、模型和密钥。'}</p>
      {config && <>
        <small>单次输出上限（Token） · 日常 {config.chat_tokens} · 推理 {config.reason_tokens} · 知识库 {config.knowledge_tokens}</small>
        <small>超时 · 常规 {config.timeout} 秒 · 推理 {config.reason_timeout} 秒</small>
        <small>最多 {config.top_k} 块 · 余弦阈值 {config.threshold} · 上下文 {config.context} 字符</small>
      </>}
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
  const [webEnabled, setWebEnabled] = useState(false)
  const [keywords, setKeywords] = useState<string>()
  const normalized = question.trim().replace(/\s+/g, ' ')
  const webQuery = keywords ?? (normalized.length <= 128 ? normalized : '')
  const [chosenMode, setChosenMode] = useState<Mode>()
  const input = useRef<HTMLTextAreaElement>(null)
  const [selection, setSelection] = useState<Selection>({ range: {}, title: '全部已索引文档', mode: 'hybrid' })
  const [revision, setRevision] = useState(0)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [current, setCurrent] = useState<Turn>()
  const [evidence, setEvidence] = useState<Source>()
  const config = useResource<Config>('/ai/config')
  const chats = useResource<Chat[]>('/ai/chats', revision)
  const history = useResource<Turn[]>(id ? '/ai/chats/' + id : null, revision)
  const latest = history.data?.at(-1)
  const mode = chosenMode ?? (latest ? turnMode(latest) : config.data?.llm ? 'chat' : 'knowledge')
  const direct = mode !== 'knowledge'
  const needsModel = direct && !config.data?.llm
  const canSend = !busy && !history.loading && !config.loading && !needsModel
  const validQuery = !webEnabled || (config.data?.web_search && !!webQuery.trim())
  const ModeIcon = modes[mode].icon
  const selected = chats.data?.find(item => item.id === id)
  const stop = useRef<AbortController | null>(null)
  const messages = useRef<HTMLDivElement>(null)
  const followReplies = useRef(true)
  const close = () => setDialog(undefined)
  const changed = () => setRevision(v => v + 1)
  useEffect(() => () => stop.current?.abort(), [])
  useEffect(() => {
    const box = messages.current
    if (box && followReplies.current) box.scrollTop = box.scrollHeight
  }, [current, history.data])
  function resetWeb() {
    setWebEnabled(false)
    setKeywords(undefined)
  }
  function switchMode(next: Mode, draft?: string) {
    if (next !== mode) resetWeb()
    setChosenMode(next)
    setError('')
    if (draft !== undefined) setQuestion(draft)
    input.current?.focus()
  }
  function choose(next: string, nextMode?: Mode) {
    followReplies.current = true
    resetWeb()
    setError('')
    setChosenMode(nextMode)
    setId(next)
    setQuestion('')
    close()
  }
  async function create(nextMode?: Mode) {
    const chat = await json<Chat>('/ai/chats', 'POST', {})
    choose(chat.id, nextMode)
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
  async function send(retry?: Turn, continuing = false) {
    const text = (retry?.question ?? question).trim()
    if (!text || !canSend || (!retry && !validQuery) || (retry && turnMode(retry) !== mode)) return
    const query = retry ? retry.scope?.web_query : webEnabled ? webQuery.trim() : undefined
    const grounded = !direct || !!query
    followReplies.current = true
    setError('')
    setBusy(true)
    const controller = new AbortController()
    stop.current = controller
    const draft: Turn = { question: text, answer: continuing && retry ? retry.answer : '',
      mode: direct ? mode : config.data?.llm ? 'generated' : 'extract', evidence: continuing && retry ? retry.evidence : [],
      scope: { web_query: query }, continuing }
    setCurrent(draft)
    try {
      const chat = id || await create(mode)
      if (!retry) { setQuestion(''); resetWeb() }
      const response = await request('/ai/chats/' + chat + '/ask', { method: 'POST', signal: controller.signal,
        body: JSON.stringify({ question: text, mode: direct ? mode : selection.mode,
          ...(direct || continuing ? {} : selection.range),
          ...(continuing ? { continue_from: retry?.id } : { regenerate: retry?.id, web_query: query }) }) })
      for await (const event of readEvents(response)) {
        if (event.type === 'error') throw new Error(event.message)
        if (event.type === 'sources') setCurrent(t => t && { ...t, evidence: event.evidence })
        if (event.type === 'delta') setCurrent(t => t && { ...t, answer: t.answer + (!grounded || !t.answer ? '' : '\n\n') + event.text })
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
  const saved = history.data ?? []
  const turns = current ? [...(current.continuing ? saved.slice(0, -1) : saved), current] : saved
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
      <div className="ai-messages" ref={messages} onScroll={event => {
        const box = event.currentTarget
        followReplies.current = box.scrollHeight - box.scrollTop - box.clientHeight < 48
      }}>
        {history.loading && !turns.length && <p role="status">正在读取对话…</p>}
        {history.error && <ErrorNotice message={history.error} retry={history.retry} />}
        {config.error && <ErrorNotice message={config.error} retry={config.retry} />}
        {!turns.length && !history.loading && !config.loading && <div className="ai-start">
          {webEnabled ? <>
            <Globe size={30} strokeWidth={1.6} />
            <h2>{direct ? '搜索公开网页' : '对照笔记与公开网页'}</h2>
            <p>发送前可以单独修改搜索词。{direct ? '本轮只使用网页摘要。' : '本轮还会检索选定的知识库资料。'}点击回答里的编号即可查看来源。</p>
          </> : direct ? <>
            <ModeIcon size={30} strokeWidth={1.6} />
            <h2>{mode === 'chat' ? '今天想聊点什么？' : '一起分析问题'}</h2>
            <p>{mode === 'chat' ? '可以直接打招呼、讨论学习计划或请我解释概念。' : '给出条件和目标，我会梳理思路、比较方案并说明依据。'}
              需要查阅笔记时，请切换到「知识库」。</p>
            {!needsModel && <button className="text-button" disabled={!!question}
              onClick={() => switchMode(mode, mode === 'chat' ? '请用生活中的例子解释什么是数据库索引。' : '有 3 天时间复习 5 章内容，每天最多学 2 章，怎样安排才能留出半天复盘？')}>
              <Pencil size={14} />{mode === 'chat' ? '用例子理解数据库索引' : '安排三天复习计划'}</button>}
          </> : <>
            <BookOpen size={30} strokeWidth={1.6} />
            <h2>从你的资料中查找答案</h2>
            <p>选择已索引的笔记、附件或网页。提问后，点击编号即可核对原文。</p>
            <button className="text-button" onClick={() => setDialog('index')}><Plus size={16} />添加知识来源</button>
          </>}
        </div>}
        {turns.map((turn, i) => <div className="ai-turn" key={turn.id || 'current'}>
          <h3>{turn.question}</h3>
          {turn.scope?.web_query && <div className="ai-search-label"><Globe size={14} />{turn.scope.web_query}</div>}
          {!turn.answer ? <p role="status">{turn.scope?.web_query ? (turn.evidence.length ? '正在整理资料并校验引用…' : '正在联网搜索…') :
            turn.mode === 'reason' ? '正在分析问题…' : turn.mode === 'chat' ? '正在回复…' :
            turn.evidence.length ? '正在生成并校验引用…' : '正在查找相关资料…'}</p> :
            turnMode(turn) !== 'knowledge' && !turn.scope?.web_query ? <Markdown excerpt body={turn.answer} open={open} /> :
            turn.mode === 'extract' && turn.evidence.length ? turn.evidence.map((source, n) =>
              <div className="ai-excerpt" key={source.chunk}>
                <button className="ai-cite" onClick={() => setEvidence(source)}>[{n + 1}]</button>
                <Markdown excerpt body={source.text} open={open} />
              </div>) :
              <Markdown body={turn.answer} open={open} cite={n => setEvidence(turn.evidence[n - 1])} />}
          {turn.evidence.length > 0 && <div className="ai-refs">
            {turn.evidence.map((source, n) => (turn.mode === 'extract' || turn.answer.includes('[' + (n + 1) + ']')) && <button className="text-button" key={source.chunk}
              onClick={() => setEvidence(source)}>[{n + 1}] {source.kind === 'web' && <Globe size={13} />} {source.filename || source.title}{source.page ? ' · 第 ' + source.page + ' 页' : ''}</button>)}
          </div>}
          {turn.continuing && <small role="status">正在继续生成…</small>}
          {turn.timings?.incomplete && <div className="ai-interruption" role="status">
            <small>{reasons[turn.timings.incomplete]}，已保留正文。</small>
            {i === turns.length - 1 && turn.timings.incomplete !== 'capacity' && mode === turnMode(turn) && <button className="text-button" disabled={!canSend}
              onClick={() => void send(turn, true)}><Play size={14} />继续生成</button>}
          </div>}
          {turn.id && <div className="button-row">
            <button className="text-button" onClick={async () => {
              try { await navigator.clipboard.writeText(turn.answer); notify('已复制回答') }
              catch { notify('复制失败，请手动选择文本') }
            }}><Copy size={14} />复制</button>
            {i === turns.length - 1 && mode === turnMode(turn) && (turn.scope?.web_query ?
              <button className="text-button" disabled={!config.data?.web_search || busy || !!question} onClick={() => {
                switchMode(mode, turn.question); setKeywords(turn.scope?.web_query); setWebEnabled(true)
              }}><RotateCw size={14} />重新搜索</button> :
              <button className="text-button" disabled={!canSend} onClick={() => void send(turn)}><RotateCw size={14} />重新生成</button>)}
            {i === turns.length - 1 && turn.mode === 'refused' && config.data?.llm && !question &&
              <button className="text-button" disabled={busy} onClick={() => switchMode('chat', turn.question)}>改用日常对话</button>}
            <TurnDetails turn={turn} />
          </div>}
        </div>)}
      </div>
      <div className="ai-bottom">
        {error && <ErrorNotice message={error} />}
        {needsModel && !config.loading && <div className="notice ai-setup" role="status">
          此模式需要生成模型。<button className="text-button" onClick={() => setDialog('models')}>查看模型服务</button>
        </div>}
        <div className="ai-composer">
          <div className="ai-tools">
            {!direct && <button className="button soft compact ai-scope" disabled={busy} onClick={() => setDialog('scope')}>
              <BookOpen size={15} /><span>{selection.title}</span><ChevronDown size={14} /></button>}
            <button className="button compact ai-search" aria-pressed={webEnabled} disabled={busy || config.loading}
              title={config.data?.web_search ? '只对此次提问联网' : '查看联网搜索配置要求'} onClick={() => {
                if (!config.data?.web_search) { setDialog('models'); return }
                if (webEnabled) resetWeb()
                else setWebEnabled(true)
              }}><Globe size={15} />联网搜索</button>
          </div>
          {webEnabled && <div className="ai-web-options">
            <label>搜索词<input type="search" maxLength={128} value={webQuery} disabled={busy}
              placeholder={normalized.length > 128 ? '问题较长，请单独填写搜索词' : '可单独填写，最多 128 个字符'}
              onChange={e => setKeywords(e.target.value)} /></label>
            <small>仅本次向 DeepSeek 搜索发送上方词语，可能额外计费。请勿包含隐私信息。</small>
          </div>}
          <textarea ref={input} placeholder={modes[mode].hint} aria-label="提问" value={question} rows={2} maxLength={1500}
            onChange={event => setQuestion(event.target.value)} disabled={busy}
            onKeyDown={e => {
              if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void send() }
            }} />
          <div className="button-row">
            <div className="segmented ai-modes" role="group" aria-label="回答模式">
              {(Object.keys(modes) as Mode[]).map(key => {
                const Icon = modes[key].icon
                return <button key={key} aria-pressed={mode === key} disabled={busy || history.loading || config.loading}
                  onClick={() => switchMode(key)}><Icon size={15} />{modes[key].name}</button>
              })}
            </div>
            {busy ? <button className="button soft" onClick={() => stop.current?.abort()}><Square size={14} />停止生成</button> :
              <button className="button primary" disabled={!question.trim() || !canSend || !validQuery} onClick={() => void send()}><Send size={15} />发送</button>}
          </div>
        </div>
        <small>{webEnabled ? (direct ? '模型将收到问题、搜索词和网页摘要。' : '模型将收到问题、搜索词、网页摘要和命中的知识库片段。') :
          direct ? '不检索知识库。使用远程模型时，问题和近期对话会发送给服务商。' :
          (!config.data?.llm ? '未配置生成模型，显示原文摘录。' : '') + privacy}</small>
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
      description={evidence.kind === 'web' ? '联网搜索摘要 · ' + localDate(evidence.fetched_at, true) :
        '回答时的证据快照 · 文档 r' + evidence.revision + ' · 第 ' + evidence.position + ' 块' + (evidence.page ? ' · 第 ' + evidence.page + ' 页' : '')}>
      {evidence.section && <h3>{evidence.section}</h3>}
      {evidence.quotes?.map(quote => <p key={quote} className="ai-match"><mark>{quote}</mark></p>)}
      <p className="ai-quote">{evidence.text}</p>
      <div className="button-row">
        {evidence.document && <button className="button soft" onClick={() => open(evidence.document)}>打开文档</button>}
        {evidence.attachment && <a href={attachmentUrl(evidence.attachment)}>下载原附件</a>}
        {evidence.url && <a href={evidence.url} target="_blank" rel="noopener noreferrer">{evidence.kind === 'web' ? '打开原始网页' : '网页原文 · ' + localDate(evidence.fetched_at, true)}</a>}
      </div>
    </Modal>}
  </section>
}
