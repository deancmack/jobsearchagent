type BatchPageProps = {
  params: { id: string }
}

export default function BatchPage({ params }: BatchPageProps) {
  return (
    <main style={{ maxWidth: 900, margin: '0 auto', padding: '2rem', fontFamily: 'sans-serif' }}>
      <h1>Batch {params.id}</h1>
      <p>
        This page will show batch progress, event history, failed-link fallback prompts, and final output.
      </p>
    </main>
  )
}
