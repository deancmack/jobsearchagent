type BatchFallbackPageProps = {
  params: { id: string }
}

export default function BatchFallbackPage({ params }: BatchFallbackPageProps) {
  return (
    <main style={{ maxWidth: 900, margin: '0 auto', padding: '2rem', fontFamily: 'sans-serif' }}>
      <h1>Fallback Input for Batch {params.id}</h1>
      <p>
        This page will sequentially prompt for pasted job descriptions when URL-based ingest fails.
      </p>
    </main>
  )
}
