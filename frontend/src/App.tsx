import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  createJob,
  createPlaylist,
  deleteJob,
  deletePlaylist,
  fetchMe,
  getJob,
  getPlaylist,
  getToken,
  listPlaylists,
  login,
  logout,
  register,
  removeLibrarySong,
  setToken,
  type Job,
  type Playlist,
  type PlaylistDetail,
  type SeparationMode,
  type Song,
  type User,
} from './api'
import { AuthPanel } from './components/AuthPanel'
import { PlaylistShelf } from './components/PlaylistShelf'
import { PracticeStudio } from './components/PracticeStudio'
import { ProcessingView } from './components/ProcessingView'
import { UploadHero } from './components/UploadHero'

type Phase = 'upload' | 'processing' | 'studio'

export default function App() {
  const [phase, setPhase] = useState<Phase>('upload')
  const [mode, setMode] = useState<SeparationMode>('two_stems')
  const [job, setJob] = useState<Job | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [user, setUser] = useState<User | null>(null)
  const [authOpen, setAuthOpen] = useState(false)
  const [authReady, setAuthReady] = useState(false)
  const [playlists, setPlaylists] = useState<Playlist[]>([])
  const [activePlaylist, setActivePlaylist] = useState<PlaylistDetail | null>(null)
  const [libraryLoading, setLibraryLoading] = useState(false)
  const pollRef = useRef<number | null>(null)

  const stopPolling = useCallback(() => {
    if (pollRef.current != null) {
      window.clearInterval(pollRef.current)
      pollRef.current = null
    }
  }, [])

  useEffect(() => () => stopPolling(), [stopPolling])

  const refreshLibrary = useCallback(async (preferredPlaylistId?: string) => {
    if (!getToken()) {
      setPlaylists([])
      setActivePlaylist(null)
      return
    }
    setLibraryLoading(true)
    try {
      const lists = await listPlaylists()
      setPlaylists(lists)
      const targetId =
        preferredPlaylistId ??
        activePlaylist?.id ??
        lists[0]?.id
      if (targetId && lists.some((p) => p.id === targetId)) {
        const detail = await getPlaylist(targetId)
        setActivePlaylist(detail)
      } else if (lists[0]) {
        const detail = await getPlaylist(lists[0].id)
        setActivePlaylist(detail)
      } else {
        setActivePlaylist(null)
      }
    } catch {
      setPlaylists([])
      setActivePlaylist(null)
    } finally {
      setLibraryLoading(false)
    }
  }, [activePlaylist?.id])

  useEffect(() => {
    const boot = async () => {
      const token = getToken()
      if (!token) {
        setAuthReady(true)
        return
      }
      try {
        const me = await fetchMe()
        setUser(me)
        await refreshLibrary()
      } catch {
        setToken(null)
        setUser(null)
      } finally {
        setAuthReady(true)
      }
    }
    void boot()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const startPolling = useCallback(
    (jobId: string) => {
      stopPolling()
      pollRef.current = window.setInterval(async () => {
        try {
          const next = await getJob(jobId)
          setJob(next)
          if (next.status === 'ready') {
            stopPolling()
            setPhase('studio')
            if (user) void refreshLibrary()
          } else if (next.status === 'error') {
            stopPolling()
            setError(next.error ?? 'Separation failed')
            setPhase('upload')
            if (user) void refreshLibrary()
          }
        } catch (err) {
          stopPolling()
          setError(err instanceof Error ? err.message : 'Lost connection to server')
          setPhase('upload')
        }
      }, 900)
    },
    [stopPolling, user, refreshLibrary],
  )

  const onUpload = async (file: File) => {
    setError(null)
    setBusy(true)
    try {
      const created = await createJob(file, mode)
      setJob(created)
      setPhase('processing')
      startPolling(created.id)
      if (user) void refreshLibrary()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Upload failed')
    } finally {
      setBusy(false)
    }
  }

  const onReset = async () => {
    stopPolling()
    // Keep saved library songs; only wipe ephemeral guest jobs
    if (job?.id && !job.saved && !user) {
      void deleteJob(job.id)
    }
    setJob(null)
    setError(null)
    setPhase('upload')
  }

  const onAuthSubmit = async (
    authMode: 'login' | 'register',
    email: string,
    password: string,
    displayName: string,
  ) => {
    const result =
      authMode === 'login'
        ? await login(email, password)
        : await register(email, password, displayName)
    setToken(result.token)
    setUser(result.user)
    await refreshLibrary()
  }

  const onLogout = async () => {
    try {
      await logout()
    } catch {
      /* ignore */
    }
    setToken(null)
    setUser(null)
    setPlaylists([])
    setActivePlaylist(null)
    await onReset()
  }

  const onSelectPlaylist = useCallback(async (id: string) => {
    setLibraryLoading(true)
    try {
      const detail = await getPlaylist(id)
      setActivePlaylist(detail)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load playlist')
    } finally {
      setLibraryLoading(false)
    }
  }, [])

  const onCreatePlaylist = async (name: string) => {
    const created = await createPlaylist(name)
    await refreshLibrary(created.id)
  }

  const onDeletePlaylist = async (id: string) => {
    await deletePlaylist(id)
    await refreshLibrary()
  }

  const onOpenSong = async (song: Song) => {
    setError(null)
    setBusy(true)
    try {
      const loaded = await getJob(song.job_id)
      setJob(loaded)
      if (loaded.status === 'ready') {
        setPhase('studio')
      } else if (loaded.status === 'error') {
        setError(loaded.error ?? 'This separation failed')
        setPhase('upload')
      } else {
        setPhase('processing')
        startPolling(loaded.id)
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not open song')
    } finally {
      setBusy(false)
    }
  }

  const onRemoveSong = async (song: Song) => {
    await removeLibrarySong(song.id)
    if (job?.id === song.job_id) {
      setJob(null)
      setPhase('upload')
    }
    await refreshLibrary(activePlaylist?.id)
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
        <div className="top-actions">
          {phase !== 'upload' && (
            <button type="button" className="ghost-btn" onClick={() => void onReset()}>
              New song
            </button>
          )}
          {authReady && (
            user ? (
              <div className="user-chip">
                <span>{user.display_name}</span>
                <button type="button" className="ghost-btn" onClick={() => void onLogout()}>
                  Sign out
                </button>
              </div>
            ) : (
              <button type="button" className="ghost-btn" onClick={() => setAuthOpen(true)}>
                Sign in
              </button>
            )
          )}
        </div>
      </header>

      {error && <div className="error-banner" role="alert">{error}</div>}

      {phase === 'upload' && (
        <>
          <UploadHero
            mode={mode}
            onModeChange={setMode}
            onUpload={onUpload}
            busy={busy}
          />
          {user ? (
            <PlaylistShelf
              playlists={playlists}
              activePlaylist={activePlaylist}
              loading={libraryLoading}
              onSelectPlaylist={(id) => void onSelectPlaylist(id)}
              onCreatePlaylist={onCreatePlaylist}
              onDeletePlaylist={onDeletePlaylist}
              onOpenSong={(song) => void onOpenSong(song)}
              onRemoveSong={onRemoveSong}
            />
          ) : (
            <p className="guest-hint">
              Sign in to keep separated songs in playlists you can reopen later.
            </p>
          )}
        </>
      )}

      {phase === 'processing' && job && <ProcessingView job={job} />}

      {phase === 'studio' && job && (
        <PracticeStudio
          title={title ?? 'Your mix'}
          stems={job.stems}
          mode={job.mode ?? mode}
        />
      )}

      <AuthPanel
        open={authOpen}
        onClose={() => setAuthOpen(false)}
        onSubmit={onAuthSubmit}
      />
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
