import type { PaperVM, ReferenceVM } from '../api/types'
import { ReviewPanel } from './ReviewPanel'

const truncate = (s: string, n: number) => (s.length > n ? s.slice(0, n - 1) + '…' : s)

function WarningText({
  text,
  refById,
}: {
  text: string
  refById: Map<string, ReferenceVM>
}) {
  const parts = text.split(/(\bref-\d+\b|\bsec-\d+\/p-\d+\b)/g)
  return (
    <>
      {parts.map((part, i) => {
        const ref = refById.get(part)
        if (ref) {
          const label = ref.title
            ? `${truncate(ref.title, 60)}${ref.year ? ` (${ref.year})` : ''}`
            : part
          return (
            <a key={i} className="warning-link" href={`#${part}`}>
              {label}
            </a>
          )
        }
        if (/^sec-\d+\/p-\d+$/.test(part)) {
          return (
            <a key={i} className="warning-link" href={`#${part}`}>
              {part}
            </a>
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
  style: string
  onStyleChange: (style: string) => void
  onReset: () => void
}

const STYLES = ['ieee', 'apa', 'vancouver']

export function ParseView({ paper, paperId, style, onStyleChange, onReset }: Props) {
  return (
    <div className="parse-view">
      <header>
        <h1>{paper.title}</h1>
        <p className="authors">{paper.authors.join(', ')}</p>
        <div className="toolbar">
          <label>
            Citation style:{' '}
            <select value={style} onChange={(e) => onStyleChange(e.target.value)}>
              {STYLES.map((s) => (
                <option key={s} value={s}>
                  {s.toUpperCase()}
                </option>
              ))}
            </select>
          </label>
          <button onClick={onReset}>Upload another</button>
        </div>
      </header>

      <ReportPanel paper={paper} />

      <ReviewPanel paperId={paperId} />

      {paper.abstract && (
        <section>
          <h2>Abstract</h2>
          <p>{paper.abstract}</p>
        </section>
      )}

      {paper.sections.map((section) => (
        <section key={section.id}>
          <h2>{section.heading || '(untitled section)'}</h2>
          {section.blocks.map((block) => (
            <p key={block.id} id={block.id}>
              {block.runs.map((run, i) =>
                run.kind === 'text' ? (
                  <span key={i}>{run.text}</span>
                ) : (
                  <a
                    key={i}
                    className="citation"
                    href={`#${run.reference_ids?.[0] ?? ''}`}
                    title={run.reference_ids?.join(', ')}
                  >
                    {run.label}
                  </a>
                ),
              )}
            </p>
          ))}
        </section>
      ))}

      <section>
        <h2>References ({paper.references.length})</h2>
        <ul className="references">
          {paper.references.map((ref) => (
            <ReferenceItem key={ref.id} reference={ref} />
          ))}
        </ul>
      </section>

      <section>
        <h2>Bibliography ({paper.style.toUpperCase()}, cited entries)</h2>
        <ul className="bibliography">
          {paper.bibliography.map((entry, i) => (
            <li key={i}>{entry}</li>
          ))}
        </ul>
      </section>
    </div>
  )
}

function ReportPanel({ paper }: { paper: PaperVM }) {
  const r = paper.parse_report
  const refById = new Map(paper.references.map((r) => [r.id, r]))
  return (
    <aside className="report">
      <h2>Parse report</h2>
      <p>
        Overall confidence: <strong>{(r.overall_confidence * 100).toFixed(0)}%</strong>
        {' · '}unparseable: {r.unparseable_refs.length}
        {' · '}low-confidence: {r.low_confidence_items.length}
      </p>
      {r.suspected_missing.length > 0 && (
        <details open>
          <summary>Suspected missed citations ({r.suspected_missing.length})</summary>
          <ul>
            {r.suspected_missing.map((s, i) => (
              <li key={i}><WarningText text={s} refById={refById} /></li>
            ))}
          </ul>
        </details>
      )}
      {r.warnings.length > 0 && (
        <details>
          <summary>Warnings ({r.warnings.length})</summary>
          <ul>
            {r.warnings.map((w, i) => (
              <li key={i}><WarningText text={w} refById={refById} /></li>
            ))}
          </ul>
        </details>
      )}
    </aside>
  )
}

function ReferenceItem({ reference }: { reference: ReferenceVM }) {
  const res = reference.resolution
  return (
    <li id={reference.id}>
      <span className="ref-text">
        {reference.title ?? reference.raw_string}
        {reference.year ? ` (${reference.year})` : ''}
      </span>{' '}
      {reference.parse_status === 'unparseable' && <span className="badge bad">unparseable</span>}
      {!reference.cited && <span className="badge muted">uncited</span>}
      {res.status === 'resolved' && res.url && (
        <a className="badge ok" href={res.url} target="_blank" rel="noreferrer">
          {res.source === 'openalex' ? 'OpenAlex' : 'Semantic Scholar'}
          {typeof res.match_confidence === 'number' && ` ${(res.match_confidence * 100).toFixed(0)}%`}
        </a>
      )}
      {res.status === 'unresolved' && <span className="badge warn">unresolved</span>}
      {res.status === 'pending' && <span className="badge muted">not resolved yet</span>}
    </li>
  )
}
