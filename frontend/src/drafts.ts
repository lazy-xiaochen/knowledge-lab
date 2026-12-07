export interface Draft {
  title: string
  body: string
  base: number
}

const prefix = 'knowledge-lab:draft:'
const memory = new Map<string, Draft>()
const keyFor = (user: string, document: string) => prefix + user + ':' + document

export function readDraft(user: string, document: string): Draft | undefined {
  const key = keyFor(user, document)
  if (memory.has(key)) return memory.get(key)
  try {
    const data = JSON.parse(sessionStorage.getItem(key) || 'null')
    if (typeof data?.title === 'string' && typeof data?.body === 'string' &&
        Number.isInteger(data?.base) && data.base > 0) return data as Draft
  } catch {
    // The editor can continue with drafts in memory when browser storage is unavailable.
  }
}

export function writeDraft(user: string, document: string, draft?: Draft): boolean {
  const key = keyFor(user, document)
  if (draft) memory.set(key, draft)
  else memory.delete(key)
  try {
    if (draft) sessionStorage.setItem(key, JSON.stringify(draft))
    else sessionStorage.removeItem(key)
    return true
  } catch {
    return false
  }
}

function draftKeys(user: string): string[] {
  const matches = (key: string) => key.startsWith(prefix + user + ':')
  const keys = [...memory.keys()].filter(matches)
  try {
    for (let i = 0; i < sessionStorage.length; i++) {
      const key = sessionStorage.key(i)
      if (key && matches(key)) keys.push(key)
    }
  } catch {
    // Keep using the keys held in memory.
  }
  return [...new Set(keys)]
}

export function hasDrafts(user: string): boolean {
  return draftKeys(user).length > 0
}

export function clearDrafts(user: string): void {
  for (const key of draftKeys(user)) {
    memory.delete(key)
    try { sessionStorage.removeItem(key) } catch { /* browser storage unavailable */ }
  }
}
