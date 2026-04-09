export default function HomePage() {
  return (
    <main style={{ maxWidth: 900, margin: '0 auto', padding: '2rem', fontFamily: 'sans-serif' }}>
      <h1>jobsearchagent</h1>
      <p>
        Interactive frontend scaffold for the job batch workflow. This app will accept job links,
        create a batch, track progress, prompt for pasted fallback descriptions when scrape/fetch fails,
        and render final text output.
      </p>
      <section style={{ marginTop: '2rem' }}>
        <h2>Planned flow</h2>
        <ol>
          <li>Submit job links</li>
          <li>Create batch in Supabase</li>
          <li>Trigger worker</li>
          <li>Pause for failed-link pasted fallback if needed</li>
          <li>Resume and render final output</li>
        </ol>
      </section>
    </main>
  )
}
