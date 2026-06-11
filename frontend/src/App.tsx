import { useEffect, useState } from 'react'
import { getPaper, uploadPaper } from './api/client'
import type { PaperResponse } from './api/types'
import { UploadView } from './views/UploadView'
import { ParseView } from './views/ParseView'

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
      <>
        <UploadView onUpload={handleUpload} busy={uploading} />
        {uploadError && <p className="error upload-error">{uploadError}</p>}
      </>
    )
  } else if (!response || response.status === 'parsing' || response.status === 'resolving') {
    content = (
      <div className="status-card">
        {uploadError ? (
          <>
            <p className="error">Lost contact with the server: {uploadError}</p>
            <button onClick={reset}>Start over</button>
          </>
        ) : response?.status === 'resolving' ? (
          <>
            <p>
              Resolving references against OpenAlex / Semantic Scholar…
              {response.progress_total ? (
                <strong>
                  {' '}{response.progress_done ?? 0}/{response.progress_total}
                </strong>
              ) : null}
            </p>
            <progress
              value={response.progress_done ?? 0}
              max={response.progress_total || 1}
            />
          </>
        ) : (
          <p>Parsing PDF with GROBID…</p>
        )}
      </div>
    )
  } else if (response.status === 'failed') {
    content = (
      <div className="status-card">
        <p className="error">Parse failed: {response.error}</p>
        <button onClick={reset}>Try another PDF</button>
      </div>
    )
  } else {
    content = response.paper && (
      <ParseView paper={response.paper} paperId={paperId} onApplied={refetch} />
    )
  }

  return (
    <div className="app-shell">
      <header className="app-bar">
        <span className="brand">Paper Improvement Agent</span>
        {paperId && response?.status === 'ready' && (
          <div className="app-bar-actions">
            <label className="style-select">
              Style{' '}
              <select value={style} onChange={(e) => setStyle(e.target.value)}>
                {STYLES.map((s) => (
                  <option key={s} value={s}>
                    {s.toUpperCase()}
                  </option>
                ))}
              </select>
            </label>
            <button
              className="secondary"
              onClick={() => window.open(`/api/papers/${paperId}/export?style=${style}`, '_blank')}
            >
              Export LaTeX
            </button>
            <button className="secondary" onClick={reset}>
              New paper
            </button>
          </div>
        )}
      </header>
      <main>{content}</main>
    </div>
  )
}
