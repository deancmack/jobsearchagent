import { NextResponse } from 'next/server'

export async function GET(_: Request, { params }: { params: { id: string } }) {
  return NextResponse.json({
    ok: true,
    batchId: params.id,
    message: 'TODO: load batch status from Supabase',
  })
}
