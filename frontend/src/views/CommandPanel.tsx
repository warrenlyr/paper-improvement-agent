import { useState } from 'react'
import { Button } from '@/components/ui/button'
import {
  Card, CardContent, CardDescription, CardHeader, CardTitle,
} from '@/components/ui/card'
import { Textarea } from '@/components/ui/textarea'
import type { CommandResponse } from '../api/types'

export function CommandPanel({
  cmd,
  busy,
  error,
  onPropose,
}: {
  cmd: CommandResponse | null
  busy: boolean
  error: string | null
  onPropose: (text: string) => void
}) {
  const [text, setText] = useState('')
  const running = cmd?.status === 'running'

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Edit with a command</CardTitle>
        <CardDescription>
          e.g. "make the introduction shorter" or "add citations to the methods section".
          Edits never break citations — every change passes the citation guard first.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3 text-sm">
        <Textarea
          value={text}
          onChange={(e) => setText(e.target.value)}
          rows={2}
          placeholder="Describe the edit…"
          disabled={busy || running}
        />
        <Button
          className="w-full"
          onClick={() => {
            onPropose(text.trim())
            setText('')
          }}
          disabled={busy || !text.trim() || running}
        >
          {running ? 'Working…' : 'Propose edit'}
        </Button>
        {error && <p className="text-destructive">{error}</p>}
        {running && <p className="text-muted-foreground">Drafting and validating the change…</p>}
        {cmd?.status === 'failed' && (
          <p className="text-destructive">Command failed: {cmd.error}</p>
        )}
        {cmd?.status === 'applied' && (
          <p className="font-medium text-green-700">
            ✓ Applied
            {cmd.applied_block_ids
              ? ` — ${cmd.applied_block_ids.length} paragraph${
                  cmd.applied_block_ids.length === 1 ? '' : 's'
                }`
              : ''}
            .
          </p>
        )}
        {cmd?.status === 'rejected' && (
          <p className="text-muted-foreground">Change rejected — nothing was modified.</p>
        )}
        {cmd?.status === 'proposed' && (
          <div className="space-y-2">
            <p className="text-muted-foreground">
              Proposed change ({cmd.intent ?? 'edit'}) — {cmd.diff.length} paragraph
              {cmd.diff.length === 1 ? '' : 's'} affected. Review the highlighted paragraphs
              in the paper and apply from the bar at the bottom.
            </p>
            {cmd.warnings.length > 0 && (
              <ul className="list-disc space-y-1 pl-5 text-muted-foreground">
                {cmd.warnings.map((w, i) => (
                  <li key={i}>{w}</li>
                ))}
              </ul>
            )}
            {cmd.diff.length === 0 && (
              <p className="text-muted-foreground">No applicable changes were produced.</p>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  )
}
