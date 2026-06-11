import { useEffect, useState } from 'react'
import { getPaper, uploadPaper } from './api/client'
import type { PaperResponse } from './api/types'
import { UploadView } from './views/UploadView'
import { ParseView } from './views/ParseView'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Progress } from '@/components/ui/progress'

const POLL_MS = 1500

const STYLES = ['ieee', 'apa', 'vancouver']

export default function App() {
  const [paperId, setPaperId] = useState<string | null>(null)
  const [style, setStyle] = useState('ieee')
  const [response, setResponse] = useState<PaperResponse | null>(null)
  const [uploadError, setUploadError] = useState<string | null>(null)
  const [uploading, setUploading] = useState(false)

  // poll while processing; refetch on style change when ready
  useEffect(() => {
    if (!paperId) return
    let cancelled = false
    const tick = async () => {
      try {
        const resp = await getPaper(paperId, style)
        if (cancelled) return
        setResponse(resp)
        if (resp.status === 'parsing' || resp.status === 'resolving') {
          timer = window.setTimeout(tick, POLL_MS)
        }
      } catch (err) {
        if (!cancelled) setUploadError(String(err))
      }
    }
    let timer = window.setTimeout(tick, 0)
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [paperId, style])

  const handleUpload = async (file: File) => {
    setUploadError(null)
    setUploading(true)
    try {
      const { id } = await uploadPaper(file)
      setPaperId(id)
      setResponse(null)
    } catch (err) {
      setUploadError(String(err))
    } finally {
      setUploading(false)
    }
  }

  const reset = () => {
    setPaperId(null)
    setResponse(null)
  }

  const refetch = async () => {
    if (!paperId) return
    try {
      setResponse(await getPaper(paperId, style))
    } catch (err) {
      setUploadError(String(err))
    }
  }

  let content
  if (!paperId) {
    content = (
      <div className="mx-auto max-w-xl space-y-4 px-4 py-16">
        <UploadView onUpload={handleUpload} busy={uploading} />
        {uploadError && (
          <Alert variant="destructive">
            <AlertDescription>{uploadError}</AlertDescription>
          </Alert>
        )}
      </div>
    )
  } else if (!response || response.status === 'parsing' || response.status === 'resolving') {
    content = (
      <Card className="mx-auto mt-16 max-w-xl">
        <CardContent className="space-y-3">
          {uploadError ? (
            <>
              <p className="text-sm text-destructive">
                Lost contact with the server: {uploadError}
              </p>
              <Button variant="outline" onClick={reset}>Start over</Button>
            </>
          ) : response?.status === 'resolving' ? (
            <>
              <p className="text-sm">
                Resolving references against OpenAlex / Semantic Scholar…
                {response.progress_total ? (
                  <strong> {response.progress_done ?? 0}/{response.progress_total}</strong>
                ) : null}
              </p>
              <Progress
                value={
                  response.progress_total
                    ? (100 * (response.progress_done ?? 0)) / response.progress_total
                    : 0
                }
              />
            </>
          ) : (
            <p className="text-sm">Parsing PDF with GROBID…</p>
          )}
        </CardContent>
      </Card>
    )
  } else if (response.status === 'failed') {
    content = (
      <Card className="mx-auto mt-16 max-w-xl">
        <CardContent className="space-y-3">
          <p className="text-sm text-destructive">Parse failed: {response.error}</p>
          <Button variant="outline" onClick={reset}>Try another PDF</Button>
        </CardContent>
      </Card>
    )
  } else {
    content = response.paper && (
      <ParseView paper={response.paper} paperId={paperId} onApplied={refetch} />
    )
  }

  return (
    <div className="min-h-screen bg-muted/40 text-foreground">
      <header className="sticky top-0 z-40 border-b bg-background/95 backdrop-blur">
        <div className="mx-auto flex h-14 max-w-7xl items-center justify-between px-4">
          <span className="font-semibold tracking-tight">Paper Improvement Agent</span>
          {paperId && response?.status === 'ready' && (
            <div className="flex items-center gap-2">
              <label className="flex items-center gap-2 text-sm text-muted-foreground">
                Style
                <select
                  className="h-9 rounded-md border border-input bg-background px-2 text-sm"
                  value={style}
                  onChange={(e) => setStyle(e.target.value)}
                >
                  {STYLES.map((s) => (
                    <option key={s} value={s}>{s.toUpperCase()}</option>
                  ))}
                </select>
              </label>
              <Button
                variant="outline"
                size="sm"
                onClick={() =>
                  window.open(`/api/papers/${paperId}/export?style=${style}`, '_blank')
                }
              >
                Export LaTeX
              </Button>
              <Button variant="outline" size="sm" onClick={reset}>New paper</Button>
            </div>
          )}
        </div>
      </header>
      <main>{content}</main>
    </div>
  )
}
