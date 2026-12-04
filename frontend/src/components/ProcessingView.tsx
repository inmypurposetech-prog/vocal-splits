import type { Job } from '../api'

type Props = {
  job: Job
}

export function ProcessingView({ job }: Props) {
  const pct = Math.round((job.progress || 0) * 100)

  return (
    <section className="processing" aria-live="polite">
      <div className="wave-ornament" aria-hidden="true">
        <span />
        <span />
        <span />
        <span />
        <span />
      </div>
      <h2>Pulling the voices apart</h2>
      <p>{job.message || 'Working…'}</p>
      <div className="progress-track" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
        <div className="progress-fill" style={{ width: `${Math.max(pct, 4)}%` }} />
      </div>
      <p>{pct}%</p>
      <p className="processing-note">
        Long songs can take several minutes on CPU. Keep this tab open — brief connection blips are OK.
      </p>
    </section>
  )
}
