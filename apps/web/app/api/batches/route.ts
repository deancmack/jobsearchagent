import { NextResponse } from 'next/server'

export async function POST() {
  return NextResponse.json({
    ok: true,
    message: 'TODO: create batch in Supabase and trigger worker',
  })
}
