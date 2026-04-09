import { BatchCreateForm } from '../components/BatchCreateForm'

export default function HomePage() {
  return (
    <main style={{ maxWidth: 900, margin: '0 auto', padding: '2rem', fontFamily: 'sans-serif' }}>
      <h1>jobsearchagent</h1>
      <p>
        Submit a batch of job links to start the workflow. The app will create a batch in Supabase,
        trigger the backend worker, and if scraping fails for any job, prompt you to paste fallback
        job descriptions one at a time.
      </p>
      <BatchCreateForm />
    </main>
  )
}
