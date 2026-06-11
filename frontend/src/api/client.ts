import type { CommandResponse, PaperResponse, ReviewResponse } from './types'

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

export async function requestReview(paperId: string): Promise<ReviewResponse> {
  const resp = await fetch(`/api/papers/${paperId}/review`, { method: 'POST' })
  if (!resp.ok) {
    const detail = await resp.json().then((b) => b.detail).catch(() => resp.status)
    throw new Error(`review request failed: ${detail}`)
  }
  return resp.json()
}

export async function getReview(paperId: string): Promise<ReviewResponse> {
  const resp = await fetch(`/api/papers/${paperId}/review`)
  if (!resp.ok) throw new Error(`review fetch failed: ${resp.status}`)
  return resp.json()
}

export async function requestCommand(paperId: string, command: string): Promise<CommandResponse> {
  const resp = await fetch(`/api/papers/${paperId}/command`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ command }),
  })
  if (!resp.ok) {
    const detail = await resp.json().then((b) => b.detail).catch(() => resp.status)
    throw new Error(`command failed: ${JSON.stringify(detail)}`)
  }
  return resp.json()
}

export async function getCommand(paperId: string): Promise<CommandResponse> {
  const resp = await fetch(`/api/papers/${paperId}/command`)
  if (!resp.ok) throw new Error(`command fetch failed: ${resp.status}`)
  return resp.json()
}

export async function resolveCommand(
  paperId: string,
  commandId: string,
  action: 'approve' | 'reject',
  blockIds?: string[],
): Promise<CommandResponse> {
  const resp = await fetch(`/api/papers/${paperId}/command/${commandId}/${action}`, {
    method: 'POST',
    ...(action === 'approve' && blockIds
      ? {
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ block_ids: blockIds }),
        }
      : {}),
  })
  if (!resp.ok) {
    const detail = await resp.json().then((b) => b.detail).catch(() => resp.status)
    throw new Error(`${action} failed: ${JSON.stringify(detail)}`)
  }
  return resp.json()
}
