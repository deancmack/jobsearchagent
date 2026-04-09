import { NextResponse } from 'next/server'

import { serverSupabase } from '../../../lib/server-supabase'

export async function POST(request: Request) {
  try {
    const body = await request.json()
    const urls = Array.isArray(body?.urls)
      ? body.urls.map((value: unknown) => String(value).trim()).filter(Boolean)
      : []

    if (!urls.length) {
      return NextResponse.json({ error: 'At least one URL is required.' }, { status: 400 })
    }

    const batchInsert = await serverSupabase
      .from('app_batches')
      .insert({
        status: 'pending',
        input_urls: urls,
        current_step: 'created',
      })
      .select('id')
      .single()

    if (batchInsert.error || !batchInsert.data) {
      return NextResponse.json({ error: batchInsert.error?.message || 'Failed to create batch.' }, { status: 500 })
    }

    const batchId = batchInsert.data.id as string
    const jobRows = urls.map((url: string, index: number) => ({
      batch_id: batchId,
      original_url: url,
      ingest_status: 'pending',
      needs_paste_fallback: false,
      pasted_text_submitted: false,
      resolution_status: 'pending',
      order_index: index,
    }))

    const jobsInsert = await serverSupabase.from('app_batch_jobs').insert(jobRows)
    if (jobsInsert.error) {
      return NextResponse.json({ error: jobsInsert.error.message }, { status: 500 })
    }

    const eventInsert = await serverSupabase.from('app_batch_events').insert({
      batch_id: batchId,
      event_type: 'batch_created',
      payload: { urls },
    })
    if (eventInsert.error) {
      return NextResponse.json({ error: eventInsert.error.message }, { status: 500 })
    }

    return NextResponse.json({ ok: true, batchId })
  } catch (error) {
    return NextResponse.json(
      { error: error instanceof Error ? error.message : 'Unexpected error creating batch.' },
      { status: 500 },
    )
  }
}
