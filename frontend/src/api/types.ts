export type PaperStatus = 'parsing' | 'resolving' | 'ready' | 'failed'

export interface RunVM {
  kind: 'text' | 'citation'
  text?: string | null
  citation_id?: string | null
  label?: string | null
  reference_ids?: string[] | null
}

export interface BlockVM {
  id: string
  runs: RunVM[]
}

export interface SectionVM {
  id: string
  heading: string
  blocks: BlockVM[]
}

export interface ResolutionVM {
  status: 'pending' | 'resolved' | 'unresolved'
  source?: 'openalex' | 'semantic_scholar' | null
  matched_id?: string | null
  url?: string | null
  match_confidence?: number | null
}

export interface ReferenceVM {
  id: string
  raw_string: string
  title?: string | null
  year?: number | null
  parse_status: 'parsed' | 'unparseable'
  parse_confidence: number
  cited: boolean
  resolution: ResolutionVM
}

export interface ParseReportVM {
  overall_confidence: number
  warnings: string[]
  unparseable_refs: string[]
  suspected_missing: string[]
  low_confidence_items: string[]
}

export interface PaperVM {
  title: string
  authors: string[]
  abstract: string
  style: string
  sections: SectionVM[]
  references: ReferenceVM[]
  bibliography: string[]
  parse_report: ParseReportVM
}

export interface PaperResponse {
  id: string
  filename: string
  status: PaperStatus
  error?: string | null
  paper?: PaperVM | null
  progress_done?: number | null
  progress_total?: number | null
}
