export type Theme = 'system' | 'light' | 'dark'
export type Layout = 'split' | 'write' | 'read'
export type Scope = 'active' | 'favorite' | 'recent' | 'archived' | 'trash'
export type Sort = 'relevance' | 'edited' | 'created' | 'viewed' | 'title'

export interface Profile {
  display_name: string
  theme: Theme
  editor_layout: Layout
  autosave_seconds: number
}

export interface User extends Profile {
  id: string
  username: string
}

export interface SettingsInfo {
  registration_open: boolean
  upload_max_bytes: number
  storage_max_bytes: number
}

export interface Folder {
  id: string
  parent_id: string | null
  name: string
}

export interface Tag {
  id: string
  name: string
}

export interface DocumentSummary {
  id: string
  folder_id: string | null
  tag_ids: string[]
  title: string
  revision: number
  snippet: string
  archived: boolean
  favorite: boolean
  pinned: boolean
  created_at: string
  updated_at: string
  last_viewed_at: string | null
  deleted_at: string | null
}

export interface KnowledgeDocument extends DocumentSummary {
  body: string
}

export interface DocumentPage {
  items: DocumentSummary[]
  total: number
  page: number
  page_size: number
}

export interface VersionSummary {
  revision: number
  title: string
  created_at: string
}

export interface Version extends VersionSummary {
  body: string
}

export interface Attachment {
  id: string
  document_id: string
  name: string
  mime: string
  size: number
  created_at: string
}

export interface Reference {
  id: string
  title: string
}

export interface Links {
  inbound: Reference[]
  outbound: Reference[]
}

export interface Graph {
  nodes: Reference[]
  edges: { source: string; target: string }[]
  truncated: boolean
}

export interface Stats {
  documents: number
  folders: number
  tags: number
  attachment_bytes: number
  storage_limit: number
  distribution: { id: string | null; name: string; count: number }[]
  activity: { date: string; edits: number; accumulated: number }[]
  recent_edits: (Reference & { at: string })[]
  recent_views: (Reference & { at: string })[]
}
