import { useEffect, useState } from 'react'
import { getPaper, uploadPaper } from './api/client'
import type { PaperResponse } from './api/types'
import { UploadView } from './views/UploadView'

const POLL_MS = 1500

export default function App() {
  const [paperId, setPaperId] = useState<string | null>(null)
  const [style] = useState('ieee') // Task 11 adds the style picker (setStyle)
  const [response, setResponse] = useState<PaperResponse | null>(null)
  const [uploadError, setUploadError] = useState<string | null>(null)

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
    try {
      const { id } = await uploadPaper(file)
      setPaperId(id)
      setResponse(null)
    } catch (err) {
      setUploadError(String(err))
    }
  }

  if (!paperId) {
    return (
      <main>
        <UploadView onUpload={handleUpload} busy={false} />
        {uploadError && <p className="error">{uploadError}</p>}
      </main>
    )
  }

  if (!response || response.status === 'parsing' || response.status === 'resolving') {
    return (
      <main>
        <p className="status">
          {response?.status === 'resolving'
            ? 'Resolving references against OpenAlex / Semantic Scholar…'
            : 'Parsing PDF with GROBID…'}
        </p>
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

  // Task 11 replaces this placeholder with <ParseView/>
  return (
    <main>
      <pre>{response.paper?.title}</pre>
      <button onClick={() => setPaperId(null)}>Upload another</button>
    </main>
  )
}
