import { Button } from '@/components/ui/button'

export function ProposalBar({
  total,
  selectedCount,
  busy,
  onApply,
  onReject,
}: {
  total: number
  selectedCount: number
  busy: boolean
  onApply: () => void
  onReject: () => void
}) {
  return (
    <div className="fixed inset-x-0 bottom-0 z-50 border-t bg-background/95 backdrop-blur">
      <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3">
        {total > 0 ? (
          <p className="text-sm">
            <strong>{selectedCount}</strong> of {total} change{total === 1 ? '' : 's'} accepted —
            skipped changes are discarded. Nothing is applied until you decide.
          </p>
        ) : (
          <p className="text-sm">No applicable changes were produced.</p>
        )}
        <div className="flex gap-2">
          <Button variant="outline" onClick={onReject} disabled={busy}>
            Reject all
          </Button>
          {total > 0 && (
            <Button onClick={onApply} disabled={busy || selectedCount === 0}>
              Apply {selectedCount === total ? 'all' : `${selectedCount} accepted`}
            </Button>
          )}
        </div>
      </div>
    </div>
  )
}
