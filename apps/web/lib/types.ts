export type BatchStatus = 'pending' | 'running' | 'paused_for_input' | 'completing' | 'done' | 'failed'

export interface AppBatch {
  id: string
  status: BatchStatus
  input_urls: string[]
  current_step: string | null
  created_at: string
  updated_at: string
}

export interface AppBatchJob {
  id: string
  batch_id: string
  original_url: string
  ingest_status: string
  needs_paste_fallback: boolean
  pasted_text_submitted: boolean
  resolution_status: string
  order_index: number
}
