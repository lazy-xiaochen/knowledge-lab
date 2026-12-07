import { useEffect, useState } from 'react'
import { api, messageOf } from './api'

export function useResource<T>(url: string | null, revision = 0) {
  const [result, setResult] = useState<{
    url: string; data?: T; error?: string; revision: number
  }>()
  const [retryCount, setRetryCount] = useState(0)
  useEffect(() => {
    if (url === null) return
    const controller = new AbortController()
    api<T>(url, { signal: controller.signal }).then(
      data => { if (!controller.signal.aborted) setResult({ url, data, revision }) },
      error => {
        if (!controller.signal.aborted) setResult({ url, error: messageOf(error), revision })
      },
    )
    return () => controller.abort()
  }, [revision, retryCount, url])
  const current = result && result.url === url ? result : undefined
  return {
    data: current?.data,
    error: current?.error,
    loading: Boolean(url && (!current || current.revision !== revision)),
    retry: () => setRetryCount(count => count + 1),
  }
}

export function useDebounce<T>(value: T, delay: number): T {
  const [settled, setSettled] = useState(value)
  useEffect(() => {
    const id = window.setTimeout(() => setSettled(value), delay)
    return () => window.clearTimeout(id)
  }, [delay, value])
  return settled
}

export function useTheme(theme: string) {
  useEffect(() => {
    const preference = matchMedia('(prefers-color-scheme: dark)')
    const apply = () => {
      document.documentElement.dataset.theme =
        theme === 'system' ? (preference.matches ? 'dark' : 'light') : theme
    }
    apply()
    preference.addEventListener('change', apply)
    return () => preference.removeEventListener('change', apply)
  }, [theme])
}

export function localDate(value: string, includeTime = false): string {
  return new Intl.DateTimeFormat('zh-CN', {
    month: 'short', day: 'numeric',
    ...(includeTime ? { hour: '2-digit', minute: '2-digit' } : {}),
  }).format(new Date(value))
}

export function byteLabel(bytes: number): string {
  if (bytes < 1024) return bytes + ' B'
  if (bytes < 1024 ** 2) return (bytes / 1024).toFixed(1) + ' KB'
  if (bytes < 1024 ** 3) return (bytes / 1024 ** 2).toFixed(1) + ' MB'
  return (bytes / 1024 ** 3).toFixed(1) + ' GB'
}
