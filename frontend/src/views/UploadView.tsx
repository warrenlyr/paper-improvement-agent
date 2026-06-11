import { useRef, useState } from 'react'
import { Button } from '@/components/ui/button'
import {
  Card, CardContent, CardDescription, CardHeader, CardTitle,
} from '@/components/ui/card'

interface Props {
  onUpload: (file: File) => void
  busy: boolean
}

export function UploadView({ onUpload, busy }: Props) {
  const inputRef = useRef<HTMLInputElement>(null)
  const [fileName, setFileName] = useState<string | null>(null)

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-2xl">Improve your paper</CardTitle>
        <CardDescription>
          Upload a research paper PDF to parse its structure, resolve its citations, and run
          an AI peer review of its claims.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <input
          ref={inputRef}
          type="file"
          accept="application/pdf"
          aria-label="Upload PDF file"
          disabled={busy}
          className="block w-full cursor-pointer text-sm text-muted-foreground file:mr-3 file:cursor-pointer file:rounded-md file:border-0 file:bg-secondary file:px-3 file:py-2 file:text-sm file:font-medium file:text-secondary-foreground"
          onChange={(e) => setFileName(e.target.files?.[0]?.name ?? null)}
        />
        <Button
          className="w-full"
          disabled={busy || !fileName}
          onClick={() => {
            const file = inputRef.current?.files?.[0]
            if (file) onUpload(file)
          }}
        >
          {busy ? 'Uploading…' : 'Upload & parse'}
        </Button>
      </CardContent>
    </Card>
  )
}
