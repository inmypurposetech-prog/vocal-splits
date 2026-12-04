import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  createJob,
  createYoutubeJob,
  deleteJob,
  getJob,
  type Job,
  type SeparationMode,
} from './api'
import { PracticeStudio } from './components/PracticeStudio'
import { ProcessingView } from './components/ProcessingView'
import { UploadHero } from './components/UploadHero'

type Phase = 'upload' | 'processing' | 'studio'

export default function App() {
  const [phase, setPhase] = useState<Phase>('upload')
  const [mode, setMode] = useState<SeparationMode>('harmony_parts')
  const [job, setJob] = useState<Job | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const pollRef = useRef<number | null>(null)

  const stopPolling = useCallback(() => {
    if (pollRef.current != null) {
      window.clearInterval(pollRef.current)
      pollRef.current = null
    }
  }, [])

  useEffect(() => () => stopPolling(), [stopPolling])

  const startPolling = useCallback(
    (jobId: string) => {
      stopPolling()
      let misses = 0
      pollRef.current = window.setInterval(async () => {
        try {
          const next = await getJob(jobId)
          misses = 0
          setJob(next)
          setError(null)
          if (next.status === 'ready') {
            stopPolling()
            setPhase('studio')
          } else if (next.status === 'error') {
            stopPolling()
            setError(next.error ?? 'Separation failed')
            setPhase('upload')
          }
        } catch (err) {
          // Tunnel blips are common on long jobs — keep waiting a while
          misses += 1
          if (misses >= 12) {
            stopPolling()
            setError(
              err instanceof Error
                ? `${err.message}. The job may still be running — refresh and try again shortly.`
                : 'Lost connection to server',
            )
            setPhase('upload')
          }
        }
      }, 1500)
    },
    [stopPolling],
  )

  const onUpload = async (file: File) => {
    setError(null)
    setBusy(true)
    try {
      const created = await createJob(file, mode)
      setJob(created)
      setPhase('processing')
      startPolling(created.id)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Upload failed')
    } finally {
      setBusy(false)
    }
  }

  const onYoutube = async (url: string) => {
    setError(null)
    setBusy(true)
    try {
      const created = await createYoutubeJob(url, mode)
      setJob(created)
      setPhase('processing')
      startPolling(created.id)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'YouTube request failed')
    } finally {
      setBusy(false)
    }
  }

  const onReset = async () => {
    stopPolling()
    if (job?.id) {
      void deleteJob(job.id)
    }
    setJob(null)
    setError(null)
    setPhase('upload')
  }

  const title = useMemo(() => {
    if (phase === 'studio' && job?.filename) return job.filename
    return null
  }, [phase, job])

  return (
    <div className="app-shell">
      <header className="top-bar">
        <a className="brand-mark" href="/" onClick={(e) => { e.preventDefault(); void onReset() }}>
          <BrandIcon />
          <span>Vocal Splits</span>
        </a>
        {phase !== 'upload' && (
          <button type="button" className="ghost-btn" onClick={() => void onReset()}>
            New song
          </button>
        )}
      </header>

      {error && <div className="error-banner" role="alert">{error}</div>}

      {phase === 'upload' && (
        <UploadHero
          mode={mode}
          onModeChange={setMode}
          onUpload={onUpload}
          onYoutube={onYoutube}
          busy={busy}
        />
      )}

      {phase === 'processing' && job && <ProcessingView job={job} />}

      {phase === 'studio' && job && (
        <PracticeStudio
          title={title ?? 'Your mix'}
          stems={job.stems}
          mode={job.mode ?? mode}
        />
      )}
    </div>
  )
}

function BrandIcon() {
  return (
    <svg viewBox="0 0 64 64" fill="none" aria-hidden="true">
      <rect width="64" height="64" rx="14" fill="#0b221c" />
      <path
        d="M18 38c0-8 4.5-14 10-16.5V14h4v7.2c5.5 2.4 10 8.4 10 16.8h-4.5c0-6.2-3.4-10.8-7.5-12.6v18.1h-4V25.4C21.9 27.2 18.5 31.8 18.5 38H18z"
        fill="#e9a319"
      />
      <circle cx="32" cy="46" r="4" fill="#8fbfb0" />
    </svg>
  )
}
