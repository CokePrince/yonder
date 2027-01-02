export type ReportFormat = 'md' | 'pdf' | 'docx'
export type Reference = {
  session_id: string
  event_id: string
  sequence_no: number
  kind: string
  media?: { url: string; mime: string; start_seconds: number; end_seconds: number }
}
export type Coverage = {
  type: 'bar_chart'
  data: { total: number; values: { key: string; label: string; count: number }[] }
}
export type ReportContent = {
  title: string
  subtitle: string
  executive_summary?: string
  recommendations?: {
    priority?: string
    title?: string
    action?: string
    detail?: string
    evidence?: string
    sources?: string[]
  }[]
  description: string[]
  sections: { title: string; findings: { text: string; sources: string[] }[] }[]
  limitations: string[]
  sample: { label: string; session_id: string; through_sequence: number; status?: string }[]
  figures: { alt: string; caption: string; asset_url: string; source?: string; section_index?: number }[]
  tables?: { title?: string; headers: string[]; rows: string[][]; section_index?: number }[]
  structured_data?: Coverage[]
  references: Record<string, Reference>
  downloads?: Partial<Record<ReportFormat, string>>
}
