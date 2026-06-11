import type { PaperResponse } from './types'

export async function uploadPaper(file: File): Promise<{ id: string }> {
  const form = new FormData()
  form.append('file', file)
  const resp = await fetch('/api/papers', { method: 'POST', body: form })
  if (!resp.ok) throw new Error(`upload failed: ${resp.status}`)
  return resp.json()
}

export async function getPaper(id: string, style: string): Promise<PaperResponse> {
  const resp = await fetch(`/api/papers/${id}?style=${encodeURIComponent(style)}`)
  if (!resp.ok) throw new Error(`fetch failed: ${resp.status}`)
  return resp.json()
}
