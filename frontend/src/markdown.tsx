import ReactMarkdown, { defaultUrlTransform } from 'react-markdown'
import rehypeKatex from 'rehype-katex'
import remarkGfm from 'remark-gfm'
import remarkMath from 'remark-math'
import { attachmentUrl } from './api'

const attachmentPattern = /^\/api\/attachments\/([a-f0-9-]{36})(?:\?inline=true)?$/i
const documentPattern = /^\/documents\/([a-f0-9-]{36})$/i

export function Markdown({ body, open, cite, excerpt }: { body: string; open: (id: string) => void; cite?: (n: number) => void; excerpt?: boolean }) {
  if (!body.trim()) return <p className="markdown-empty">这里还是空的。写几行 Markdown，预览会随内容更新。</p>
  return <article className="markdown">
    <ReactMarkdown skipHtml remarkPlugins={[remarkGfm, remarkMath]}
      rehypePlugins={[[rehypeKatex, { trust: false, maxExpand: 256, maxSize: 10 }]]}
      urlTransform={(url, key) => key === 'src' ? (attachmentPattern.test(url) ? url : '') : defaultUrlTransform(url)}
      components={{
        a({ href, children }) {
          if (excerpt) return <span>{children}</span>
          if (cite) {
            const hit = /^#evidence-(\d+)$/.exec(href ?? '')
            return hit ? <button className="ai-cite" onClick={() => cite(Number(hit[1]))}>[{hit[1]}]</button> : <span>{children}</span>
          }
          const internal = href && documentPattern.exec(href)
          if (internal) return <a href={href} onClick={event => {
            if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
            event.preventDefault()
            open(internal[1])
          }}>{children}</a>
          if (!href) return <span>{children}</span>
          return <a href={href} target={href.startsWith('#') ? undefined : '_blank'} rel="noopener noreferrer">{children}</a>
        },
        img({ src, alt }) {
          if (cite || excerpt) return <span>{alt}</span>
          const attachment = typeof src === 'string' && attachmentPattern.exec(src)
          return attachment
            ? <img src={attachmentUrl(attachment[1], true)} alt={alt || ''} loading="lazy" />
            : <span className="image-fallback">[外部图片{alt ? ' · ' + alt : ''}]</span>
        },
      }}
    >{cite ? body.replace(/\[(\d+)\]/g, '[$1](#evidence-$1)') : body}</ReactMarkdown>
  </article>
}
