import { NextResponse } from 'next/server'

export async function POST(_: Request, { params }: { params: { id: string } }) {
  return NextResponse.json({
    ok: true,
    batchId: params.id,
    message: 'TODO: save pasted fallback text and signal worker resume',
  })
}
