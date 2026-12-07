import { Activity, BookOpen, Database, Folder, Network, Tag } from 'lucide-react'
import { useState } from 'react'
import { ErrorNotice } from './components'
import { byteLabel, localDate, useResource } from './hooks'
import type { Graph, Stats } from './types'

export function GraphView({ open }: { open: (id: string) => void }) {
  const resource = useResource<Graph>('/graph?limit=400')
  const [focus, setFocus] = useState('')
  const [search, setSearch] = useState('')
  const data = resource.data
  const degrees = new Map<string, number>()
  for (const edge of data?.edges ?? []) {
    degrees.set(edge.source, (degrees.get(edge.source) ?? 0) + 1)
    degrees.set(edge.target, (degrees.get(edge.target) ?? 0) + 1)
  }
  const center = data?.nodes.find(node => node.id === focus)
    || data?.nodes.reduce<(typeof data.nodes)[number] | undefined>((best, node) =>
      !best || (degrees.get(node.id) ?? 0) > (degrees.get(best.id) ?? 0) ? node : best, undefined)
  const community = new Set<string>()
  for (const edge of data?.edges ?? []) {
    if (edge.source === center?.id) community.add(edge.target)
    if (edge.target === center?.id) community.add(edge.source)
  }
  const connected = (data?.nodes ?? []).filter(node => community.has(node.id))
  const shown = connected.slice(0, 18)
  const positions = new Map<string, { x: number; y: number }>()
  if (center) positions.set(center.id, { x: 400, y: 232 })
  shown.forEach((node, index) => {
    const angle = 2 * Math.PI * index / shown.length - Math.PI / 2
    positions.set(node.id, { x: 400 + 295 * Math.cos(angle), y: 232 + 165 * Math.sin(angle) })
  })
  const nodeList = (data?.nodes ?? []).filter(node => node.title.toLowerCase().includes(search.trim().toLowerCase()))

  return <section className="insight-page" aria-labelledby="graph-heading">
    <header className="insight-title"><span className="insight-icon"><Network size={22} /></span><div>
      <h1 id="graph-heading">关系图谱</h1><p>查看文档引用及反向链接，选择节点即可打开文档。</p></div></header>
    {resource.error && <ErrorNotice message={resource.error} retry={resource.retry} />}
    {resource.loading && <p role="status">正在读取关系…</p>}
    {data && !data.nodes.length && <p className="insight-empty">创建文档后，即可在这里探索文档关系。</p>}
    {center && data && <div className="graph-workspace">
      <div className="graph-surface">
        <div className="graph-caption">{data.nodes.length} 篇文档 · {data.edges.length} 条引用
          {data.truncated && <small>图谱已按展示上限截断。</small>}</div>
        <svg viewBox="0 0 800 465" role="group" aria-label="当前文档及相邻引用">
          <defs><marker id="arrow" viewBox="0 0 10 10" refX="10" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
            <path d="M 0 0 L 10 5 L 0 10 z" fill="currentColor" /></marker></defs>
          {data.edges.map(edge => {
            const a = positions.get(edge.source)
            const b = positions.get(edge.target)
            if (!a || !b) return null
            const length = Math.hypot(a.x - b.x, a.y - b.y)
            return <line key={edge.source + edge.target} x1={a.x} y1={a.y}
              x2={b.x - (b.x - a.x) * 16 / length} y2={b.y - (b.y - a.y) * 16 / length} markerEnd="url(#arrow)" />
          })}
          {[center, ...shown].map(node => {
            const point = positions.get(node.id)!
            const isCenter = node.id === center.id
            const label = Array.from(node.title)
            return <g key={node.id} transform={'translate(' + point.x + ',' + point.y + ')'}
              className={isCenter ? 'graph-node graph-center' : 'graph-node'}
              tabIndex={0} role="link" aria-label={'打开 ' + node.title} onClick={() => open(node.id)}
              onKeyDown={event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); open(node.id) } }}>
              <title>{node.title}</title><circle r={isCenter ? 17 : 11} />
              <text y={isCenter ? 38 : 31} textAnchor="middle">{label.slice(0, 12).join('') + (label.length > 12 ? '…' : '')}</text>
            </g>
          })}
        </svg>
        <p className="muted graph-note">{connected.length
          ? '显示与「' + center.title + '」相连的 ' + shown.length + ' / ' + connected.length + ' 个节点。'
          : '「' + center.title + '」还没有引用关系。'}</p>
        {connected.length > shown.length && <div className="graph-overflow">
          {connected.slice(shown.length).map(node => <button className="text-button"
            key={node.id} onClick={() => open(node.id)}>{node.title}</button>)}
        </div>}
      </div>
      <aside className="graph-browser">
        <label>聚焦文档<input type="search" placeholder="筛选图谱节点" value={search} onChange={event => setSearch(event.target.value)} /></label>
        {!nodeList.length && <p className="muted">没有匹配节点。</p>}
        {nodeList.map(node => <button className={'text-button' + (node.id === center.id ? ' current' : '')}
          key={node.id} onClick={() => setFocus(node.id)}>{node.title}<small>{degrees.get(node.id) ?? 0}</small></button>)}
      </aside>
    </div>}
  </section>
}

export function StatsView({ open }: { open: (id: string) => void }) {
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
  const resource = useResource<Stats>('/stats?' + new URLSearchParams({ timezone: zone }))
  const data = resource.data
  const maximum = Math.max(1, data?.documents ?? 0)
  const trend = data?.activity.map((point, index) =>
    (24 + index * 660 / 181) + ',' + (134 - 106 * point.accumulated / maximum),
  ).join(' ')
  return <section className="insight-page" aria-labelledby="stats-heading">
    <header className="insight-title"><span className="insight-icon"><Activity size={22} /></span><div>
      <h1 id="stats-heading">知识统计</h1><p>跟踪知识积累、内容编辑与附件存储。</p></div></header>
    {resource.error && <ErrorNotice message={resource.error} retry={resource.retry} />}
    {resource.loading && <p role="status">正在汇总数据…</p>}
    {data && <>
      <div className="stat-summary">
        <div><span><BookOpen size={16} />文档</span><strong>{data.documents}</strong></div>
        <div><span><Folder size={16} />文件夹</span><strong>{data.folders}</strong></div>
        <div><span><Tag size={16} />标签</span><strong>{data.tags}</strong></div>
        <div><span><Database size={16} />附件存储</span><strong>{byteLabel(data.attachment_bytes)}</strong>
          <small>额度 {byteLabel(data.storage_limit)}</small></div>
      </div>
      <section className="report-block"><h2>知识积累</h2><p>最近 26 周仍保留的文档累计数量，含归档。</p>
        <svg className="trend-chart" viewBox="0 0 710 150" role="img"
          aria-label={'累计趋势，当前 ' + data.documents + ' 篇'}>
          <line x1="24" y1="134" x2="684" y2="134" /><line x1="24" y1="28" x2="684" y2="28" />
          <polyline points={trend} fill="none" />
        </svg>
        <div className="date-scale"><span>{data.activity[0]?.date}</span><span>{data.activity.at(-1)?.date}</span></div>
      </section>
      <section className="report-block"><h2>编辑活跃度</h2><p>每天创建或保存的内容版本。时区 {zone}。</p>
        <div className="heatmap" aria-label="26 周编辑热力图">{data.activity.map(item =>
          <span key={item.date} className={'heat level-' + Math.min(4, item.edits)}
            title={item.date + ' · ' + item.edits + ' 个版本'} aria-label={item.date + ' ' + item.edits + ' 个版本'} />)}</div>
      </section>
      <div className="reports-grid">
        <section className="report-block"><h2>目录分布</h2>
          {!data.distribution.length && <p className="muted">暂无文档。</p>}
          {data.distribution.map(item => <label className="distribution" key={item.id || 'root'}>
            <span>{item.name} <strong>{item.count}</strong></span><progress value={item.count} max={maximum} /></label>)}
        </section>
        <section className="report-block"><h2>最近阅读与编辑</h2>
          <div className="two-columns">{([['最近阅读', data.recent_views], ['最近编辑', data.recent_edits]] as const).map(([title, items]) =>
            <div key={title}><h3>{title}</h3>
              {!items.length && <p className="muted">暂无记录。</p>}
              {items.map(item => <button className="text-button stats-link" key={item.id} onClick={() => open(item.id)}>
                {item.title}<small>{localDate(item.at, true)}</small></button>)}
            </div>)}</div>
        </section>
      </div>
    </>}
  </section>
}
