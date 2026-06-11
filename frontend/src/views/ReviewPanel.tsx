import { useEffect, useRef, useState } from 'react'
import { getReview, requestReview } from '../api/client'
import type { FindingType, FindingVM, ReviewResponse } from '../api/types'

const POLL_MS = 2000

const TYPE_LABELS: Record<FindingType, string> = {
  unsupported: 'Unsupported claims',
  weak_support: 'Weakly supported claims',
  unverifiable: 'Unverifiable claims',
  uncited_claim: 'Uncited claims with candidate sources',
  missing_work: 'Uncited claims — no source found',
}

const TYPE_ORDER: FindingType[] = [
  'unsupported',
  'weak_support',
  'unverifiable',
  'uncited_claim',
  'missing_work',
]

export function ReviewPanel({ paperId }: { paperId: string }) {
  const [review, setReview] = useState<ReviewResponse | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const timerRef = useRef<number | undefined>(undefined)

  // poll while running
  useEffect(() => {
    if (review?.status !== 'running') return
    let cancelled = false
    const tick = async () => {
      try {
        const resp = await getReview(paperId)
        if (cancelled) return
        setReview(resp)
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
  }, [paperId, review?.status])

  const start = async () => {
    setError(null)
    setBusy(true)
    try {
      setReview(await requestReview(paperId))
    } catch (err) {
      setError(String(err))
    } finally {
      setBusy(false)
    }
  }

  if (!review || review.status === 'failed') {
    return (
      <section className="review-panel">
        <h2>Peer review</h2>
        <p className="hint">
          Extracts claims and checks them against real OpenAlex / Semantic Scholar records.
        </p>
        {review?.status === 'failed' && <p className="error">Review failed: {review.error}</p>}
        {error && <p className="error">{error}</p>}
        <button onClick={start} disabled={busy}>
          {busy ? 'Starting…' : review ? 'Retry review' : 'Run peer review'}
        </button>
      </section>
    )
  }

  if (review.status === 'running') {
    const total = review.progress_total ?? 0
    return (
      <section className="review-panel">
        <h2>Peer review</h2>
        {total > 0 ? (
          <>
            <p>
              Checking claims… <strong>{review.progress_done ?? 0}/{total}</strong>
            </p>
            <progress value={review.progress_done ?? 0} max={total} />
          </>
        ) : (
          <p>Extracting claims…</p>
        )}
        {error && <p className="error">{error}</p>}
      </section>
    )
  }

  const result = review.result
  if (!result) return null
  const grouped = TYPE_ORDER.map(
    (t) => [t, result.findings.filter((f) => f.type === t)] as const,
  ).filter(([, fs]) => fs.length > 0)

  return (
    <section className="review-panel">
      <h2>Peer review</h2>
      <p className="review-stats">
        {result.stats.claims_total} claims checked · {result.stats.supported} supported ·{' '}
        {result.findings.length} findings
      </p>
      {grouped.length === 0 && (
        <p>No issues found — every checked claim was supported by its cited source.</p>
      )}
      {grouped.map(([type, findings]) => (
        <details key={type} open>
          <summary>
            {TYPE_LABELS[type]} ({findings.length})
          </summary>
          <ul className="findings">
            {findings.map((f, i) => (
              <FindingItem key={i} finding={f} />
            ))}
          </ul>
        </details>
      ))}
      <button onClick={start} disabled={busy}>
        Re-run review
      </button>
    </section>
  )
}

function FindingItem({ finding }: { finding: FindingVM }) {
  return (
    <li className={`finding finding-${finding.type}`}>
      <blockquote>“{finding.claim_text}”</blockquote>
      <p>{finding.message}</p>
      <p className="finding-meta">
        {finding.source ? (
          <>
            <a href={finding.source.url ?? '#'} target="_blank" rel="noreferrer">
              {finding.source.title}
              {finding.source.year ? ` (${finding.source.year})` : ''}
            </a>{' '}
            <span className="badge muted">
              {finding.source.source === 'openalex' ? 'OpenAlex' : 'Semantic Scholar'}
            </span>{' '}
            <span className="badge muted">{finding.source.method} search</span>
          </>
        ) : (
          <span className="badge warn">no source found</span>
        )}
        {finding.block_id && (
          <>
            {' '}
            <a className="warning-link" href={`#${finding.block_id}`}>
              go to paragraph
            </a>
          </>
        )}
      </p>
    </li>
  )
}
