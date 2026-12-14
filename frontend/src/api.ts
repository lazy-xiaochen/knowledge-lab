export class ApiError extends Error {
  constructor(readonly status: number, readonly code: string, message: string) {
    super(message)
    this.name = 'ApiError'
  }
}

export const SESSION_EXPIRED = 'knowledge-lab:session-expired'

export async function request(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers)
  if (init.method && init.method !== 'GET') headers.set('X-KL-Request', '1')
  if (typeof init.body === 'string') headers.set('Content-Type', 'application/json')

  let response: Response
  try {
    response = await fetch('/api' + path, { ...init, headers, credentials: 'same-origin' })
  } catch (error) {
    if (init.signal?.aborted) throw error
    throw new Error('无法连接服务，请检查网络后重试。', { cause: error })
  }

  if (!response.ok) {
    const data = await response.json().catch(() => null)
    const code = data?.error?.code ?? 'http_error'
    if (code === 'unauthorized' && path !== '/auth/me') {
      window.dispatchEvent(new Event(SESSION_EXPIRED))
    }
    const fallback = response.status === 413 ? '请求超过大小限制。' : '服务暂时无法完成请求。'
    throw new ApiError(response.status, code, data?.error?.message ?? fallback)
  }
  return response
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await request(path, init)
  return (response.status === 204 ? undefined : await response.json()) as T
}

export function json<T>(path: string, method: string, payload: unknown): Promise<T> {
  return api<T>(path, { method, body: JSON.stringify(payload) })
}

export function messageOf(error: unknown): string {
  return error instanceof Error ? error.message : '请求失败，请重试。'
}

export function attachmentUrl(id: string, inline = false): string {
  return '/api/attachments/' + id + (inline ? '?inline=true' : '')
}

export function downloadDraft(title: string, body: string): void {
  const url = URL.createObjectURL(new Blob([body], { type: 'text/markdown;charset=utf-8' }))
  const link = document.createElement('a')
  link.href = url
  link.download = (title || '草稿') + '.md'
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 2000)
}
