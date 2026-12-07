import { useEffect, useRef, useState } from 'react'
import { getDocument, GlobalWorkerOptions, type PDFDocumentProxy } from 'pdfjs-dist'
import workerPath from 'pdfjs-dist/build/pdf.worker.min.mjs?url'
import { messageOf } from './api'
import { ErrorNotice } from './components'

GlobalWorkerOptions.workerSrc = workerPath

export default function PdfPreview({ url }: { url: string }) {
  const [pdf, setPdf] = useState<PDFDocumentProxy>()
  const [page, setPage] = useState(1)
  const [error, setError] = useState('')
  const canvas = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const task = getDocument({
      url, useWasm: false, maxImageSize: 16_000_000, stopAtErrors: true, disableFontFace: true,
      isOffscreenCanvasSupported: false,
    })
    let alive = true
    task.promise.then(result => { if (alive) setPdf(result) })
      .catch(error => { if (alive) setError(messageOf(error)) })
    return () => { alive = false; void task.destroy().catch(() => undefined) }
  }, [url])
  useEffect(() => {
    if (!pdf) return
    let alive = true
    let cancel: (() => void) | undefined
    pdf.getPage(page).then(value => {
      if (!alive || !canvas.current) return
      const surface = canvas.current
      const natural = value.getViewport({ scale: 1 })
      const scale = Math.min(1.7, 1050 / natural.width, 1600 / natural.height)
      const viewport = value.getViewport({ scale })
      surface.width = Math.ceil(viewport.width)
      surface.height = Math.ceil(viewport.height)
      const rendering = value.render({ canvas: surface, viewport })
      cancel = () => rendering.cancel()
      return rendering.promise
    }).catch(error => { if (alive) setError(messageOf(error)) })
    return () => { alive = false; cancel?.() }
  }, [page, pdf])
  return <>
    {error && <ErrorNotice message={error} />}
    {!pdf && !error && <p role="status">正在读取 PDF…</p>}
    {pdf && <div className="pager">
      <button className="button soft" disabled={page <= 1} onClick={() => setPage(p => p - 1)}>上一页</button>
      <span>{page} / {pdf.numPages}</span>
      <button className="button soft" disabled={page >= pdf.numPages} onClick={() => setPage(p => p + 1)}>下一页</button>
    </div>}
    <canvas ref={canvas} className="pdf-page" hidden={!pdf || Boolean(error)} aria-label={'PDF 第 ' + page + ' 页'} />
  </>
}
