import { useEffect, useRef, useState } from 'react'
import { getCommand, requestCommand, resolveCommand } from '../api/client'
import type { CommandResponse } from '../api/types'

const POLL_MS = 2000

export function CommandPanel({
  paperId,
  onApplied,
}: {
  paperId: string
  onApplied: () => void
}) {
  const [text, setText] = useState('')
  const [cmd, setCmd] = useState<CommandResponse | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const timerRef = useRef<number | undefined>(undefined)

  useEffect(() => {
    if (cmd?.status !== 'running') return
    let cancelled = false
    const tick = async () => {
      try {
        const resp = await getCommand(paperId)
        if (cancelled) return
        setCmd(resp)
        if (resp.status === 'running') timerRef.current = window.setTimeout(tick, POLL_MS)
      } catch (err) {
        if (!cancelled) setError(String(err))
      }
    }
    timerRef.current = window.setTimeout(tick, POLL_MS)
    return () => {
      cancelled = true
      window.clearTimeout(timerRef.current)
    }
  }, [paperId, cmd?.status])

  const run = async () => {
    if (!text.trim()) return
    setError(null)
    setBusy(true)
    try {
      setCmd(await requestCommand(paperId, text.trim()))
      setText('')
    } catch (err) {
      setError(String(err))
    } finally {
      setBusy(false)
    }
  }

  const decide = async (action: 'approve' | 'reject') => {
    if (!cmd) return
    setBusy(true)
    setError(null)
    try {
      const resp = await resolveCommand(paperId, cmd.id, action)
      setCmd(resp)
      if (resp.status === 'applied') onApplied()
    } catch (err) {
      setError(String(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="command-panel">
      <h2>Edit with a command</h2>
      <p className="hint">
        e.g. “make the introduction shorter” or “add citations to the methods section”.
        Edits never break citations — every change passes the citation guard first.
      </p>
      <textarea
        value={text}
        onChange={(e) => setText(e.target.value)}
        rows={2}
        placeholder="Describe the edit…"
        disabled={busy || cmd?.status === 'running'}
      />
      <button onClick={run} disabled={busy || !text.trim() || cmd?.status === 'running'}>
        {cmd?.status === 'running' ? 'Working…' : 'Propose edit'}
      </button>
      {error && <p className="error">{error}</p>}
      {cmd?.status === 'running' && <p>Drafting and validating the change…</p>}
      {cmd?.status === 'failed' && <p className="error">Command failed: {cmd.error}</p>}
      {cmd?.status === 'applied' && <p className="applied-note">✓ Change applied.</p>}
      {cmd?.status === 'rejected' && <p className="hint">Change rejected — nothing was modified.</p>}
      {cmd?.status === 'proposed' && (
        <div className="proposal">
          <p className="hint">
            Proposed change ({cmd.intent ?? 'edit'}) — {cmd.diff.length} paragraph
            {cmd.diff.length === 1 ? '' : 's'} affected. Nothing is applied until you approve.
          </p>
          {cmd.warnings.length > 0 && (
            <ul className="warnings">
              {cmd.warnings.map((w, i) => (
                <li key={i} className="hint">{w}</li>
              ))}
            </ul>
          )}
          {cmd.diff.map((d) => (
            <div key={d.block_id} className="block-diff">
              <p className="diff-target">
                <a className="warning-link" href={`#${d.block_id}`}>{d.block_id}</a>
              </p>
              {d.before_text && <p className="diff-before">{d.before_text}</p>}
              <p className="diff-after">{d.after_text}</p>
              {(d.citations_added.length > 0 || d.citations_removed.length > 0) && (
                <p className="finding-meta">
                  {d.citations_added.map((c, i) => (
                    <span key={`a${i}`} className="badge ok">+ {c}</span>
                  ))}{' '}
                  {d.citations_removed.map((c, i) => (
                    <span key={`r${i}`} className="badge bad">− {c}</span>
                  ))}
                </p>
              )}
            </div>
          ))}
          {cmd.diff.length === 0 && (
            <p className="hint">No applicable changes were produced.</p>
          )}
          <div className="proposal-actions">
            <button onClick={() => decide('approve')} disabled={busy || cmd.diff.length === 0}>
              Approve & apply
            </button>
            <button className="secondary" onClick={() => decide('reject')} disabled={busy}>
              Reject
            </button>
          </div>
        </div>
      )}
    </section>
  )
}
