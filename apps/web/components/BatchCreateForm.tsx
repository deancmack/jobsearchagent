'use client'

import { useState } from 'react'
import { useRouter } from 'next/navigation'

export function BatchCreateForm() {
  const [value, setValue] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const router = useRouter()

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setSubmitting(true)
    setError(null)

    const urls = value
      .split('\n')
      .map((line) => line.trim())
      .filter(Boolean)

    if (!urls.length) {
      setSubmitting(false)
      setError('Please enter at least one job URL.')
      return
    }

    const response = await fetch('/api/batches', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ urls }),
    })

    const payload = await response.json()
    if (!response.ok || !payload.batchId) {
      setSubmitting(false)
      setError(payload.error || 'Failed to create batch.')
      return
    }

    router.push(`/batch/${payload.batchId}`)
  }

  return (
    <form onSubmit={handleSubmit} style={{ display: 'grid', gap: '1rem', marginTop: '1.5rem' }}>
      <label style={{ display: 'grid', gap: '0.5rem' }}>
        <span>Paste job links (one per line)</span>
        <textarea
          value={value}
          onChange={(event) => setValue(event.target.value)}
          rows={10}
          placeholder="https://example.com/job-1\nhttps://example.com/job-2"
          style={{ width: '100%', padding: '0.75rem', fontFamily: 'monospace' }}
        />
      </label>
      <button type="submit" disabled={submitting} style={{ width: 'fit-content', padding: '0.75rem 1rem' }}>
        {submitting ? 'Creating batch…' : 'Create batch'}
      </button>
      {error ? <p style={{ color: 'crimson' }}>{error}</p> : null}
    </form>
  )
}
