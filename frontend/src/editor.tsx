import { markdown } from '@codemirror/lang-markdown'
import CodeMirror, { EditorView } from '@uiw/react-codemirror'
import {
  AlertCircle, Archive, ArrowDownToLine, BookOpen, Check, ChevronRight, Clock3, Columns2, Folder as FolderIcon, History, Link2,
  LoaderCircle, Paperclip, PenLine, Pin, RotateCcw, Save, Star, Trash2,
} from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { api, downloadDraft, json, messageOf } from './api'
import { AttachmentPanel } from './attachment-panel'
import { ErrorNotice, Modal, TagDot } from './components'
import { readDraft, writeDraft, type Draft } from './drafts'
import { Classification, HistoryPanel, References } from './editor-dialogs'
import { localDate, useDebounce } from './hooks'
import { Markdown } from './markdown'
import { IndexButton } from './knowledge-index'
import type { Attachment, Folder, KnowledgeDocument, Layout, Tag, User } from './types'

const extensions = [markdown(), EditorView.lineWrapping, EditorView.contentAttributes.of({ 'aria-label': 'Markdown 正文' })]
type Panel = 'classify' | 'references' | 'history' | 'attachments'

function asDraft(doc: KnowledgeDocument): Draft {
  return { title: doc.title, body: doc.body, base: doc.revision }
}

const sameText = (a: Draft, b: Draft) => a.title === b.title && a.body === b.body
const labelFor = (value: string) => value.replace(/[\\[\]]/g, '\\$&')

export function Editor({ initial, user, folders, tags, open, removed, invalidate, notify }: {
  initial: KnowledgeDocument; user: User; folders: Folder[]; tags: Tag[]
  open: (id: string) => void; removed: () => void; invalidate: () => void; notify: (text: string) => void
}) {
  const [doc, setDoc] = useState(initial)
  const [draft, setDraft] = useState(() => readDraft(user.id, initial.id) ?? asDraft(initial))
  const [layout, setLayout] = useState<Layout>(user.editor_layout)
  const [panel, setPanel] = useState<Panel>()
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const [storageError, setStorageError] = useState(false)
  const [remote, setRemote] = useState<KnowledgeDocument>()
  const savedRef = useRef(doc)
  const draftRef = useRef(draft)
  const busy = useRef(false)
  const dirty = !sameText(draft, asDraft(doc))
  const preview = useDebounce(draft.body, 110)
  const path = '/documents/' + initial.id
  const readOnly = Boolean(doc.deleted_at)

  const applyDraft = useCallback((next: Draft, baseline = savedRef.current) => {
    draftRef.current = next
    setDraft(next)
    const stored = writeDraft(user.id, baseline.id, sameText(next, asDraft(baseline)) ? undefined : next)
    setStorageError(!stored)
  }, [user.id])

  const incorporate = useCallback((next: KnowledgeDocument, requested: Draft) => {
    // Undoing back to the old baseline clears storage while a save may still be in flight.
    const cached = readDraft(user.id, next.id) ?? draftRef.current
    savedRef.current = next
    setDoc(next)
    if (!sameText(cached, requested)) applyDraft({ ...cached, base: next.revision }, next)
    else applyDraft(asDraft(next), next)
    invalidate()
  }, [applyDraft, invalidate, user.id])

  const save = useCallback(async (): Promise<boolean> => {
    if (busy.current) return false
    const current = draftRef.current
    if (sameText(current, asDraft(savedRef.current))) return true
    if (!current.title.trim()) {
      setError('请输入文档标题。')
      return false
    }
    if (Array.from(current.body).length > 600_000) {
      setError('文档正文最多支持 600,000 个字符。请下载草稿或拆分文档。')
      return false
    }
    if (savedRef.current.deleted_at) return false
    busy.current = true
    setPending(true)
    setError('')
    try {
      const result = await json<KnowledgeDocument>(path, 'PATCH', {
        expected_revision: current.base, title: current.title, body: current.body,
      })
      incorporate(result, current)
      return true
    } catch (error) {
      setError(messageOf(error))
      return false
    } finally {
      busy.current = false
      setPending(false)
    }
  }, [incorporate, path])

  useEffect(() => {
    if (!dirty || !user.autosave_seconds || pending || error || readOnly) return
    const timer = window.setTimeout(() => { void save() }, user.autosave_seconds * 1000)
    return () => window.clearTimeout(timer)
  }, [dirty, draft, error, pending, readOnly, save, user.autosave_seconds])

  useEffect(() => {
    const keyboardSave = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's' && !readOnly) {
        event.preventDefault()
        void save()
      }
    }
    const unload = (event: BeforeUnloadEvent) => {
      if (dirty) {
        event.preventDefault()
        event.returnValue = ''
      }
    }
    window.addEventListener('keydown', keyboardSave)
    window.addEventListener('beforeunload', unload)
    return () => {
      window.removeEventListener('keydown', keyboardSave)
      window.removeEventListener('beforeunload', unload)
    }
  }, [dirty, readOnly, save])

  function edit(next: Partial<Draft>) {
    applyDraft({ ...draftRef.current, ...next })
    setError('')
  }

  async function mutate(
    operation: (revision: number) => Promise<KnowledgeDocument | void>, success: string,
  ): Promise<boolean> {
    if (busy.current) return false
    if (!readOnly && !(await save())) {
      notify('请先解决文档保存问题。')
      return false
    }
    if (busy.current || !sameText(draftRef.current, asDraft(savedRef.current)) && !readOnly) return false
    busy.current = true
    setPending(true)
    setError('')
    try {
      const previous = asDraft(savedRef.current)
      const next = await operation(previous.base)
      if (next) incorporate(next, previous)
      else {
        writeDraft(user.id, doc.id)
        removed()
        invalidate()
      }
      notify(success)
      return true
    } catch (error) {
      const message = messageOf(error)
      setError(message)
      notify(message)
      return false
    } finally {
      busy.current = false
      setPending(false)
    }
  }

  function patch(changes: Record<string, unknown>, success: string) {
    return mutate(expected_revision => json<KnowledgeDocument>(path, 'PATCH', { ...changes, expected_revision }), success)
  }

  async function compare() {
    try {
      setRemote(await api<KnowledgeDocument>(path))
    } catch (error) {
      setError(messageOf(error))
    }
  }

  function insertAttachment(file: Attachment) {
    const image = file.mime.startsWith('image/')
    const reference = (image ? '!' : '') + '[' + labelFor(file.name) + '](/api/attachments/' + file.id +
      (image ? '?inline=true' : '') + ')'
    edit({ body: draftRef.current.body + '\n\n' + reference + '\n' })
    setPanel(undefined)
    if (layout === 'read') setLayout('split')
  }

  function insertReference(title: string, id: string) {
    edit({ body: draftRef.current.body + '\n\n[' + labelFor(title) + '](/documents/' + id + ')\n' })
    setPanel(undefined)
    if (layout === 'read') setLayout('split')
  }

  const location = folders.find(folder => folder.id === doc.folder_id)
  const parent = folders.find(folder => folder.id === location?.parent_id)
  const reading = readOnly || layout === 'read'
  const ownerTags = tags.filter(tag => doc.tag_ids.includes(tag.id))
  const heading = (
    <div className="document-heading">
      {readOnly ? <h1>{doc.title}</h1> : <textarea rows={1} className="document-title" aria-label="文档标题" maxLength={180}
        value={draft.title} onKeyDown={event => { if (event.key === 'Enter' && !event.nativeEvent.isComposing) event.preventDefault() }}
        onChange={event => edit({ title: event.target.value.replace(/[\r\n]+/g, ' ') })} />}
      <div className="document-meta">
        <span><Clock3 size={13} /> 编辑于 {localDate(doc.updated_at, true)}</span>
        <span>{(readOnly ? doc.body : draft.body).length.toLocaleString()} 字符</span>
        {ownerTags.map(tag => <span className="pill" key={tag.id}><TagDot name={tag.name} />{tag.name}</span>)}
        {!readOnly && <button className="text-button" onClick={() => setPanel('classify')}>整理分类</button>}
        {!readOnly && <IndexButton id={doc.id} folders={folders} tags={tags} notify={notify} changed={invalidate} />}
      </div>
    </div>
  )
  return <section className="editor" aria-label="文档工作区">
    <div className="editor-top">
      <div className="editor-location"><FolderIcon size={16} />
        {parent && <><span className="parent-folder">{parent.name}</span><ChevronRight size={14} /></>}
        <span className="folder-name">{location?.name ?? '根目录'}</span>
        {readOnly && <span className="pill">回收站</span>}
        {doc.archived && <span className="pill">已归档</span>}
      </div>
      <div className="editor-quick">
        {!readOnly && <>
          <button className="icon-button" aria-label={doc.pinned ? '取消置顶' : '置顶'}
            title={doc.pinned ? '取消置顶' : '置顶'} aria-pressed={doc.pinned} disabled={pending}
            onClick={() => void patch({ pinned: !doc.pinned }, doc.pinned ? '已取消置顶' : '已置顶')}><Pin size={17} /></button>
          <button className="icon-button favorite-toggle" aria-label={doc.favorite ? '取消收藏' : '收藏'}
            title={doc.favorite ? '取消收藏' : '收藏'} aria-pressed={doc.favorite} disabled={pending}
            onClick={() => void patch({ favorite: !doc.favorite }, doc.favorite ? '已取消收藏' : '已收藏')}><Star size={18} /></button>
        </>}
        <button className="icon-button" aria-label="附件" title="附件" onClick={() => setPanel('attachments')}><Paperclip size={17} /></button>
        {!readOnly && <button className="icon-button" aria-label="文档引用" title="文档引用" onClick={() => setPanel('references')}><Link2 size={18} /></button>}
        {!readOnly && <button className="icon-button" disabled={pending} aria-label={doc.archived ? '取消归档' : '归档文档'}
          title={doc.archived ? '取消归档' : '归档文档'}
          onClick={() => void patch({ archived: !doc.archived }, doc.archived ? '文档已取消归档' : '文档已归档')}>
          <Archive size={17} /></button>}
        {readOnly && <button className="button soft" disabled={pending} onClick={() => void mutate(
          expected_revision => json<KnowledgeDocument>(path + '/restore', 'POST', { expected_revision }), '文档已恢复',
        )}><RotateCcw size={15} />恢复</button>}
        <button className="icon-button trash-action" disabled={pending}
          aria-label={readOnly ? '永久删除' : '移入回收站'} title={readOnly ? '永久删除' : '移入回收站'}
          onClick={() => {
            if (!confirm(readOnly ? '永久删除此文档及其全部历史和附件？此操作无法撤销。' : '将此文档移入回收站？')) return
            void mutate(revision => api<void>(path + (readOnly ? '/permanent' : '') + '?expected_revision=' +
              revision, { method: 'DELETE' }), readOnly ? '文档已永久删除' : '文档已移入回收站')
          }}><Trash2 size={17} /></button>
        <a className="icon-button" href={'/api' + path + '/markdown'} aria-label="导出 Markdown" title="导出 Markdown">
          <ArrowDownToLine size={18} /></a>
      </div>
    </div>
    <div className="editor-toolbar">
      {!readOnly && <div className="segmented" aria-label="编辑器视图">
        {([['read', BookOpen, '阅读'], ['write', PenLine, '编辑'], ['split', Columns2, '预览']] as const).map(
          ([id, Icon, name]) => <button key={id} aria-pressed={layout === id} onClick={() => setLayout(id)}>
            <Icon size={15} />{name}</button>,
        )}
      </div>}
      <div className="editor-tools">
        <button className="button history-trigger" aria-label="历史版本" title="历史版本" onClick={() => setPanel('history')}><History size={17} />历史版本</button>
        <span role="status" className={'save-state' + (error ? ' danger' : dirty ? ' unsaved' : '')}>
          {pending ? <LoaderCircle size={13} className="spinner" /> : error ? <AlertCircle size={15} /> : dirty ? <Clock3 size={14} /> : <Check size={15} />}
          r{doc.revision} · {readOnly ? '只读' : pending ? '正在保存' : error ? '保存未完成' : dirty ? (storageError ? '未保存 · 内存草稿' : '未保存 · 本页草稿') : '已同步'}
        </span>
        {!readOnly && <button className="button primary compact save-button" title="保存 (Ctrl / ⌘ + S)" disabled={pending || !dirty} onClick={() => void save()}>
          <Save size={16} />{error && dirty ? '重试保存' : '保存'}</button>}
      </div>
    </div>
    {error && <div className="editor-error">
      <ErrorNotice message={error} />
      {dirty && <div className="button-row">
        <button className="button soft" onClick={() => void compare()}>查看服务器版本</button>
        <button className="button soft" onClick={() => downloadDraft(draft.title, draft.body)}>下载未保存草稿</button>
      </div>}
    </div>}
    {readOnly && dirty && <div className="notice">本标签页还有未保存草稿。恢复文档后可继续处理，
      或<button className="text-button" onClick={() => downloadDraft(draft.title, draft.body)}>下载草稿</button>。</div>}
    {!reading && heading}
    <div className={'editor-content layout-' + (readOnly ? 'read' : layout)}>
      {!readOnly && layout !== 'read' && <div className="source-pane">
        <div className="pane-label">MARKDOWN</div>
        <CodeMirror value={draft.body} extensions={extensions} basicSetup={{ foldGutter: false, highlightActiveLine: false }}
          theme={document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light'}
          placeholder="写下你的 Markdown…" onChange={body => edit({ body })} />
      </div>}
      {(readOnly || layout !== 'write') && <div className="preview-pane">
        {reading && heading}
        {layout === 'split' && !readOnly && <div className="pane-label">预览</div>}
        <Markdown body={readOnly ? doc.body : preview} open={open} />
      </div>}
    </div>
    {panel === 'classify' && <Classification doc={doc} folders={folders} tags={tags} close={() => setPanel(undefined)}
      apply={(folder_id, tag_ids) => patch({ folder_id, tag_ids }, '分类已保存')} />}
    {panel === 'references' && <References doc={doc} open={open} insert={insertReference} close={() => setPanel(undefined)} />}
    {panel === 'history' && <HistoryPanel doc={doc} close={() => setPanel(undefined)} restore={revision => mutate(
      expected_revision => json<KnowledgeDocument>(path + '/versions/' + revision + '/restore', 'POST', { expected_revision }), '历史版本已恢复',
    )} />}
    {panel === 'attachments' && <AttachmentPanel id={doc.id} readOnly={readOnly} insert={insertAttachment}
      close={() => setPanel(undefined)} notify={notify} />}
    {remote && <Modal title="对比草稿与服务器版本" close={() => setRemote(undefined)} wide
      description="服务器内容可能来自另一个标签页。请在选择前核对两份内容。">
      <div className="two-columns">
        <section><h3>我的草稿 · {draft.title}</h3><pre className="text-preview">{draft.body}</pre></section>
        <section><h3>服务器 r{remote.revision} · {remote.title}</h3><pre className="text-preview">{remote.body}</pre></section>
      </div>
      <div className="button-row">
        <button className="button soft" onClick={() => downloadDraft(draft.title, draft.body)}>下载草稿</button>
        <button className="button soft" onClick={() => {
          if (!confirm('使用服务器内容并丢弃本页草稿？')) return
          savedRef.current = remote
          setDoc(remote)
          applyDraft(asDraft(remote), remote)
          setError('')
          setRemote(undefined)
        }}>采用服务器内容</button>
        {!remote.deleted_at && <button className="button primary" onClick={() => {
          if (!confirm('以本页草稿为内容保存新版本？')) return
          savedRef.current = remote
          setDoc(remote)
          applyDraft({ ...draft, base: remote.revision }, remote)
          setRemote(undefined)
          void save()
        }}>保存草稿为新版本</button>}
      </div>
    </Modal>}
  </section>
}
