import { useRef, useState } from 'react'

interface Props {
  onUpload: (file: File) => void
  busy: boolean
}

export function UploadView({ onUpload, busy }: Props) {
  const inputRef = useRef<HTMLInputElement>(null)
  const [fileName, setFileName] = useState<string | null>(null)

  return (
    <div className="upload-view">
      <h1>Paper Improvement Agent</h1>
      <p>Upload a research paper PDF to parse its structure and citations.</p>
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
