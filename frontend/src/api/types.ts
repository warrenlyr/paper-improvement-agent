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

export type ReviewStatus = 'running' | 'done' | 'failed'

export type FindingType =
  | 'missing_work'
  | 'uncited_claim'
  | 'weak_support'
  | 'unsupported'
  | 'unverifiable'

export interface WorkVM {
  external_id: string
  source: 'openalex' | 'semantic_scholar'
  title: string
  authors: string[]
  year?: number | null
  url?: string | null
  abstract?: string | null
  method: 'keyword' | 'relevance' | 'embedding'
}

export interface FindingVM {
  type: FindingType
  claim_text: string
  block_id?: string | null
  message: string
  source?: WorkVM | null
  confidence?: number | null
}

export interface ReviewStatsVM {
  claims_total: number
  cited_claims: number
  uncited_claims: number
  supported: number
}

export interface ReviewResultVM {
  findings: FindingVM[]
  stats: ReviewStatsVM
}

export interface ReviewResponse {
  id: string
  status: ReviewStatus
  error?: string | null
  result?: ReviewResultVM | null
  progress_done?: number | null
  progress_total?: number | null
}

export type CommandStatus = 'running' | 'proposed' | 'applied' | 'rejected' | 'failed'

export interface BlockDiffVM {
  block_id: string
  before_text: string
  after_text: string
  citations_added: string[]
  citations_removed: string[]
}

export interface CommandResponse {
  id: string
  status: CommandStatus
  command: string
  intent?: string | null
  error?: string | null
  diff: BlockDiffVM[]
  warnings: string[]
  applied_block_ids?: string[] | null
}
