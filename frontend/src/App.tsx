import { useEffect, useState } from 'react'
import { getPaper, uploadPaper } from './api/client'
import type { PaperResponse } from './api/types'
import { UploadView } from './views/UploadView'
import { ParseView } from './views/ParseView'

const POLL_MS = 1500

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

  if (!paperId) {
    return (
      <main>
        <UploadView onUpload={handleUpload} busy={uploading} />
        {uploadError && <p className="error">{uploadError}</p>}
      </main>
    )
  }

  if (!response || response.status === 'parsing' || response.status === 'resolving') {
    return (
      <main>
        {uploadError ? (
          <>
            <p className="error">Lost contact with the server: {uploadError}</p>
            <button onClick={() => setPaperId(null)}>Start over</button>
          </>
        ) : (
          <div className="status">
            {response?.status === 'resolving' ? (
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
        )}
      </main>
    )
  }

  if (response.status === 'failed') {
    return (
      <main>
        <p className="error">Parse failed: {response.error}</p>
        <button onClick={() => setPaperId(null)}>Try another PDF</button>
      </main>
    )
  }

  return (
    <main>
      {response.paper && (
        <ParseView
          paper={response.paper}
          paperId={paperId}
          style={style}
          onStyleChange={setStyle}
          onReset={() => setPaperId(null)}
        />
      )}
    </main>
  )
}
