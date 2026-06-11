import { useEffect, useRef, useState } from 'react'
import { getReview, requestReview } from '../api/client'
import type { FindingType, FindingVM, ReviewResponse } from '../api/types'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Progress } from '@/components/ui/progress'

const POLL_MS = 2000

const TYPE_LABELS: Record<FindingType, string> = {
  unsupported: 'Unsupported claims',
  weak_support: 'Weakly supported claims',
  unverifiable: 'Unverifiable claims',
  uncited_claim: 'Uncited claims with candidate sources',
  missing_work: 'Uncited claims — no source found',
}

const TYPE_ORDER: FindingType[] = [
  'unsupported', 'weak_support', 'unverifiable', 'uncited_claim', 'missing_work',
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
      <Card>
        <CardHeader>
          <CardTitle className="text-base">Peer review</CardTitle>
          <CardDescription>
            Extracts claims and checks them against real OpenAlex / Semantic Scholar records.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          {review?.status === 'failed' && (
            <p className="text-sm text-destructive">Review failed: {review.error}</p>
          )}
          {error && <p className="text-sm text-destructive">{error}</p>}
          <Button className="w-full" onClick={start} disabled={busy}>
            {busy ? 'Starting…' : review ? 'Retry review' : 'Run peer review'}
          </Button>
        </CardContent>
      </Card>
    )
  }

  if (review.status === 'running') {
    const total = review.progress_total ?? 0
    return (
      <Card>
        <CardHeader>
          <CardTitle className="text-base">Peer review</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          {total > 0 ? (
            <>
              <p className="text-sm">
                Checking claims… <strong>{review.progress_done ?? 0}/{total}</strong>
              </p>
              <Progress value={(100 * (review.progress_done ?? 0)) / total} />
            </>
          ) : (
            <p className="text-sm">Extracting claims…</p>
          )}
          {error && <p className="text-sm text-destructive">{error}</p>}
        </CardContent>
      </Card>
    )
  }

  const result = review.result
  if (!result) return null
  const grouped = TYPE_ORDER.map(
    (t) => [t, result.findings.filter((f) => f.type === t)] as const,
  ).filter(([, fs]) => fs.length > 0)

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Peer review</CardTitle>
        <CardDescription>
          {result.stats.claims_total} claims checked · {result.stats.supported} supported ·{' '}
          {result.findings.length} findings
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3 text-sm">
        {grouped.length === 0 && (
          <p>No issues found — every checked claim was supported by its cited source.</p>
        )}
        {grouped.map(([type, findings]) => (
          <details key={type} open>
            <summary className="cursor-pointer font-medium">
              {TYPE_LABELS[type]} ({findings.length})
            </summary>
            <ul className="mt-2 space-y-3">
              {findings.map((f, i) => (
                <FindingItem key={i} finding={f} />
              ))}
            </ul>
          </details>
        ))}
        <Button variant="outline" className="w-full" onClick={start} disabled={busy}>
          Re-run review
        </Button>
      </CardContent>
    </Card>
  )
}

function FindingItem({ finding }: { finding: FindingVM }) {
  return (
    <li className="space-y-1 rounded-md border p-2">
      <blockquote className="border-l-2 pl-2 italic text-muted-foreground">
        “{finding.claim_text}”
      </blockquote>
      <p>{finding.message}</p>
      <p className="flex flex-wrap items-center gap-1">
        {finding.source ? (
          <>
            <a
              className="text-primary underline-offset-2 hover:underline"
              href={finding.source.url ?? '#'}
              target="_blank"
              rel="noreferrer"
            >
              {finding.source.title}
              {finding.source.year ? ` (${finding.source.year})` : ''}
            </a>
            <Badge variant="secondary">
              {finding.source.source === 'openalex' ? 'OpenAlex' : 'Semantic Scholar'}
            </Badge>
            <Badge variant="secondary">{finding.source.method} search</Badge>
          </>
        ) : (
          <Badge variant="outline">no source found</Badge>
        )}
        {finding.block_id && (
          <a
            className="text-primary underline-offset-2 hover:underline"
            href={`#${finding.block_id}`}
          >
            go to paragraph
          </a>
        )}
      </p>
    </li>
  )
}
