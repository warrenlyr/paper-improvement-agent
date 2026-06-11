import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import type { BlockDiffVM } from '../api/types'

export function ProposedBlock({
  diff,
  accepted,
  busy,
  onToggle,
}: {
  diff: BlockDiffVM
  accepted: boolean
  busy: boolean
  onToggle: () => void
}) {
  return (
    <div
      id={diff.block_id}
      className={`space-y-2 rounded-lg border p-3 ${
        accepted ? 'border-green-400/60 bg-green-50/40' : 'border-dashed opacity-75'
      }`}
    >
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
          Proposed change
        </span>
        <Button
          size="sm"
          variant={accepted ? 'default' : 'outline'}
          aria-pressed={accepted}
          disabled={busy}
          onClick={onToggle}
        >
          {accepted ? 'Accepted' : 'Skipped'}
        </Button>
      </div>
      {diff.before_text && (
        <p className="rounded bg-red-50 p-2 leading-7 text-red-900/70 line-through decoration-red-400/60">
          {diff.before_text}
        </p>
      )}
      {diff.after_text ? (
        <p className="rounded bg-green-50 p-2 leading-7 text-green-950">{diff.after_text}</p>
      ) : (
        <p className="rounded bg-green-50/40 p-2 text-sm italic text-green-800/60">(paragraph deleted)</p>
      )}
      {(diff.citations_added.length > 0 || diff.citations_removed.length > 0) && (
        <p className="flex flex-wrap gap-1">
          {diff.citations_added.map((c, i) => (
            <Badge key={`a${i}`}>+ {c}</Badge>
          ))}
          {diff.citations_removed.map((c, i) => (
            <Badge key={`r${i}`} variant="destructive">− {c}</Badge>
          ))}
        </p>
      )}
    </div>
  )
}
