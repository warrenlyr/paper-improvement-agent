import type { PaperVM, ReferenceVM } from '../api/types'
import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { useCommand } from '../hooks/useCommand'
import { CommandPanel } from './CommandPanel'
import { ProposalBar } from './ProposalBar'
import { ProposedBlock } from './ProposedBlock'
import { ReviewPanel } from './ReviewPanel'

const truncate = (s: string, n: number) => (s.length > n ? s.slice(0, n - 1) + '…' : s)

const LINK_CLASS = 'text-primary underline-offset-2 hover:underline'

function WarningText({
  text,
  refById,
}: {
  text: string
  refById: Map<string, ReferenceVM>
}) {
  // sec-[\w-]+ also matches the synthetic abstract section (sec-abstract/p-0)
  const parts = text.split(/(\bref-\d+\b|\bsec-[\w-]+\/p-\d+\b)/g)
  return (
    <>
      {parts.map((part, i) => {
        const ref = refById.get(part)
        if (ref) {
          const label = ref.title
            ? `${truncate(ref.title, 60)}${ref.year ? ` (${ref.year})` : ''}`
            : part
          return (
            <a key={i} className={LINK_CLASS} href={`#${part}`}>{label}</a>
          )
        }
        if (/^sec-[\w-]+\/p-\d+$/.test(part)) {
          return (
            <a key={i} className={LINK_CLASS} href={`#${part}`}>{part}</a>
          )
        }
        return <span key={i}>{part}</span>
      })}
    </>
  )
}

interface Props {
  paper: PaperVM
  paperId: string
  onApplied: () => void
}

export function ParseView({ paper, paperId, onApplied }: Props) {
  const { cmd, error, busy, selected, propose, toggle, decide } = useCommand(paperId, onApplied)
  const proposal = cmd?.status === 'proposed' ? cmd : null
  const diffByBlock = new Map((proposal?.diff ?? []).map((d) => [d.block_id, d] as const))

  return (
    <div
      className={`mx-auto grid max-w-7xl gap-6 px-4 py-6 lg:grid-cols-[minmax(0,1fr)_380px] ${
        proposal ? 'pb-24' : ''
      }`}
    >
      <article className="space-y-8 rounded-xl border bg-background p-6 shadow-sm sm:p-8">
        <header className="space-y-2">
          <h1 className="text-2xl font-semibold leading-snug">{paper.title}</h1>
          <p className="text-sm text-muted-foreground">{paper.authors.join(', ')}</p>
        </header>

        {paper.abstract && (
          <section className="space-y-2">
            <h2 className="text-lg font-semibold">Abstract</h2>
            <p className="leading-7">{paper.abstract}</p>
          </section>
        )}

        {paper.sections.map((section) => (
          <section key={section.id} className="space-y-3">
            <h2 className="text-lg font-semibold">
              {section.heading || '(untitled section)'}
            </h2>
            {section.blocks.map((block) => {
              const d = diffByBlock.get(block.id)
              if (d) {
                return (
                  <ProposedBlock
                    key={block.id}
                    diff={d}
                    accepted={selected.has(block.id)}
                    busy={busy}
                    onToggle={() => toggle(block.id)}
                  />
                )
              }
              return (
                <p key={block.id} id={block.id} className="leading-7">
                  {block.runs.map((run, i) =>
                    run.kind === 'text' ? (
                      <span key={i}>{run.text}</span>
                    ) : (
                      <a
                        key={i}
                        className="font-medium text-primary"
                        href={`#${run.reference_ids?.[0] ?? ''}`}
                        title={run.reference_ids?.join(', ')}
                      >
                        {run.label}
                      </a>
                    ),
                  )}
                </p>
              )
            })}
          </section>
        ))}

        <section className="space-y-3">
          <h2 className="text-lg font-semibold">References ({paper.references.length})</h2>
          <ul className="space-y-2 text-sm">
            {paper.references.map((ref) => (
              <ReferenceItem key={ref.id} reference={ref} />
            ))}
          </ul>
        </section>

        <section className="space-y-3">
          <h2 className="text-lg font-semibold">
            Bibliography ({paper.style.toUpperCase()}, cited entries)
          </h2>
          <ul className="space-y-1 text-sm text-muted-foreground">
            {paper.bibliography.map((entry, i) => (
              <li key={i}>{entry}</li>
            ))}
          </ul>
        </section>
      </article>

      <aside className={`space-y-4 lg:sticky lg:top-20 lg:self-start lg:overflow-y-auto ${
        proposal ? 'lg:max-h-[calc(100vh-12rem)]' : 'lg:max-h-[calc(100vh-6rem)]'
      }`}>
        <ReportPanel paper={paper} />
        <CommandPanel cmd={cmd} busy={busy} error={error} onPropose={propose} />
        <ReviewPanel paperId={paperId} />
      </aside>
      {proposal && (
        <ProposalBar
          total={proposal.diff.length}
          selectedCount={proposal.diff.filter((d) => selected.has(d.block_id)).length}
          busy={busy}
          onApply={() => decide('approve')}
          onReject={() => decide('reject')}
        />
      )}
    </div>
  )
}

function ReportPanel({ paper }: { paper: PaperVM }) {
  const r = paper.parse_report
  const refById = new Map(paper.references.map((ref) => [ref.id, ref]))
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Parse report</CardTitle>
      </CardHeader>
      <CardContent className="space-y-2 text-sm">
        <p>
          Overall confidence: <strong>{(r.overall_confidence * 100).toFixed(0)}%</strong>
          {' · '}unparseable: {r.unparseable_refs.length}
          {' · '}low-confidence: {r.low_confidence_items.length}
        </p>
        {r.suspected_missing.length > 0 && (
          <details open>
            <summary className="cursor-pointer font-medium">
              Suspected missed citations ({r.suspected_missing.length})
            </summary>
            <ul className="mt-2 list-disc space-y-1 pl-5 text-muted-foreground">
              {r.suspected_missing.map((s, i) => (
                <li key={i}><WarningText text={s} refById={refById} /></li>
              ))}
            </ul>
          </details>
        )}
        {r.warnings.length > 0 && (
          <details>
            <summary className="cursor-pointer font-medium">
              Warnings ({r.warnings.length})
            </summary>
            <ul className="mt-2 list-disc space-y-1 pl-5 text-muted-foreground">
              {r.warnings.map((w, i) => (
                <li key={i}><WarningText text={w} refById={refById} /></li>
              ))}
            </ul>
          </details>
        )}
      </CardContent>
    </Card>
  )
}

function ReferenceItem({ reference }: { reference: ReferenceVM }) {
  const res = reference.resolution
  return (
    <li id={reference.id} className="leading-6">
      <span>
        {reference.title ?? reference.raw_string}
        {reference.year ? ` (${reference.year})` : ''}
      </span>{' '}
      {reference.parse_status === 'unparseable' && (
        <Badge variant="destructive">unparseable</Badge>
      )}
      {!reference.cited && <Badge variant="secondary">uncited</Badge>}
      {res.status === 'resolved' && res.url && (
        <a href={res.url} target="_blank" rel="noreferrer">
          <Badge>
            {res.source === 'openalex' ? 'OpenAlex' : 'Semantic Scholar'}
            {typeof res.match_confidence === 'number' &&
              ` ${(res.match_confidence * 100).toFixed(0)}%`}
          </Badge>
        </a>
      )}
      {res.status === 'unresolved' && <Badge variant="outline">unresolved</Badge>}
      {res.status === 'pending' && <Badge variant="secondary">not resolved yet</Badge>}
    </li>
  )
}
