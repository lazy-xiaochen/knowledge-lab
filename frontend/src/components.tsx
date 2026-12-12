import * as Dialog from '@radix-ui/react-dialog'
import { FlaskConical, RotateCw, X } from 'lucide-react'
import { useState, type ReactNode } from 'react'

export function TagDot({ name }: { name: string }) {
  const tone = Array.from(name).reduce((hash, char) => (hash * 31 + char.charCodeAt(0)) % 7, 0)
  return <i className={'tag-dot tone-' + tone} aria-hidden="true" />
}

export function Brand() {
  return <span className="brand"><span className="brand-mark"><FlaskConical size={19} /></span>
    <span>Knowledge Lab<small>知识实验室</small></span></span>
}

export function Modal({ title, description, children, close, wide = false }: {
  title: string; description?: string; children: ReactNode; close: () => void; wide?: boolean
}) {
  const [opener] = useState(() => document.activeElement)
  return <Dialog.Root open onOpenChange={value => { if (!value) close() }}>
    <Dialog.Portal>
      <Dialog.Overlay className="modal-overlay" />
      <Dialog.Content className={'modal' + (wide ? ' modal-wide' : '')}
        onCloseAutoFocus={event => {
          if (opener instanceof HTMLElement && opener.isConnected) {
            event.preventDefault()
            opener.focus({ preventScroll: true })
          }
        }}>
        <header className="modal-heading">
          <div><Dialog.Title>{title}</Dialog.Title>
            <Dialog.Description className={description ? '' : 'sr-only'}>
              {description || title}
            </Dialog.Description></div>
          <Dialog.Close asChild><button className="icon-button" aria-label="关闭"><X size={18} /></button></Dialog.Close>
        </header>
        {children}
      </Dialog.Content>
    </Dialog.Portal>
  </Dialog.Root>
}

export function ErrorNotice({ message, retry }: { message: string; retry?: () => void }) {
  return <div className="notice error" role="alert">{message}
    {retry && <button className="button soft" type="button" onClick={retry}>
      <RotateCw size={14} />重试</button>}
  </div>
}

export function Highlight({ text, query }: { text: string; query: string }) {
  const terms = Array.from(new Set(query.trim().split(/\s+/).filter(Boolean)))
  if (!terms.length) return text
  const pattern = terms.sort((a, b) => b.length - a.length)
    .map(term => term.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|')
  return <>{text.split(new RegExp('(' + pattern + ')', 'giu')).map(
    (part, index) => index % 2 ? <mark key={index}>{part}</mark> : part,
  )}</>
}
