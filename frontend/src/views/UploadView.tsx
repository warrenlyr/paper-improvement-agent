import { useRef, useState } from 'react'

interface Props {
  onUpload: (file: File) => void
  busy: boolean
}

export function UploadView({ onUpload, busy }: Props) {
  const inputRef = useRef<HTMLInputElement>(null)
  const [fileName, setFileName] = useState<string | null>(null)

  return (
    <div className="upload-card">
      <h1>Improve your paper</h1>
      <p className="hint">
        Upload a research paper PDF to parse its structure, resolve its citations, and run an
        AI peer review of its claims.
      </p>
      <input
        ref={inputRef}
        type="file"
        accept="application/pdf"
        disabled={busy}
        onChange={(e) => setFileName(e.target.files?.[0]?.name ?? null)}
      />
      <button
        disabled={busy || !fileName}
        onClick={() => {
          const file = inputRef.current?.files?.[0]
          if (file) onUpload(file)
        }}
      >
        {busy ? 'Uploading…' : 'Upload & parse'}
      </button>
    </div>
  )
}
