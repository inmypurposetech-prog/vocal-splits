const TOKEN_KEY = 'vocal_splits_token'

export type JobStatus = 'queued' | 'processing' | 'ready' | 'error'

export type StemInfo = {
  name: string
  label: string
  url: string
}

export type SeparationMode = 'two_stems' | 'four_stems'

export type Job = {
  id: string
  status: JobStatus
  progress: number
  message: string
  filename: string | null
  mode: SeparationMode | null
  stems: StemInfo[]
  error: string | null
  saved?: boolean
}

export type User = {
  id: string
  email: string
  display_name: string
}

export type Song = {
  id: string
  job_id: string
  title: string
  mode: SeparationMode | string
  status: string
  created_at: string
}

export type Playlist = {
  id: string
  name: string
  created_at: string
  song_count: number
}

export type PlaylistDetail = {
  id: string
  name: string
  created_at: string
  songs: Song[]
}

export function getToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_KEY)
  } catch {
    return null
  }
}

export function setToken(token: string | null) {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token)
    else localStorage.removeItem(TOKEN_KEY)
  } catch {
    /* ignore */
  }
}

async function parseError(res: Response): Promise<string> {
  const detail = await res.json().catch(() => null)
  if (typeof detail?.detail === 'string') return detail.detail
  return `Request failed (${res.status})`
}

function authHeaders(): HeadersInit {
  const token = getToken()
  return token ? { Authorization: `Bearer ${token}` } : {}
}

export async function createJob(file: File, mode: SeparationMode): Promise<Job> {
  const body = new FormData()
  body.append('file', file)
  const res = await fetch(`/api/jobs?mode=${encodeURIComponent(mode)}`, {
    method: 'POST',
    headers: authHeaders(),
    body,
  })
  if (!res.ok) throw new Error(await parseError(res))
  return res.json()
}

export async function getJob(id: string): Promise<Job> {
  const res = await fetch(`/api/jobs/${id}`, { headers: authHeaders() })
  if (!res.ok) throw new Error(await parseError(res))
  return res.json()
}

export async function deleteJob(id: string): Promise<void> {
  const res = await fetch(`/api/jobs/${id}`, {
    method: 'DELETE',
    headers: authHeaders(),
  })
  if (!res.ok && res.status !== 400 && res.status !== 403) {
    // Saved songs intentionally reject DELETE — treat as soft success for UI reset
    throw new Error(await parseError(res))
  }
}

export async function register(
  email: string,
  password: string,
  displayName?: string,
): Promise<{ token: string; user: User }> {
  const res = await fetch('/api/auth/register', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      email,
      password,
      display_name: displayName || undefined,
    }),
  })
  if (!res.ok) throw new Error(await parseError(res))
  return res.json()
}

export async function login(
  email: string,
  password: string,
): Promise<{ token: string; user: User }> {
  const res = await fetch('/api/auth/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email, password }),
  })
  if (!res.ok) throw new Error(await parseError(res))
  return res.json()
}

export async function logout(): Promise<void> {
  const res = await fetch('/api/auth/logout', {
    method: 'POST',
    headers: authHeaders(),
  })
  if (!res.ok && res.status !== 401) throw new Error(await parseError(res))
}

export async function fetchMe(): Promise<User> {
  const res = await fetch('/api/auth/me', { headers: authHeaders() })
  if (!res.ok) throw new Error(await parseError(res))
  return res.json()
}

export async function listPlaylists(): Promise<Playlist[]> {
  const res = await fetch('/api/playlists', { headers: authHeaders() })
  if (!res.ok) throw new Error(await parseError(res))
  return res.json()
}

export async function getPlaylist(id: string): Promise<PlaylistDetail> {
  const res = await fetch(`/api/playlists/${id}`, { headers: authHeaders() })
  if (!res.ok) throw new Error(await parseError(res))
  return res.json()
}

export async function createPlaylist(name: string): Promise<Playlist> {
  const res = await fetch('/api/playlists', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ name }),
  })
  if (!res.ok) throw new Error(await parseError(res))
  return res.json()
}

export async function deletePlaylist(id: string): Promise<void> {
  const res = await fetch(`/api/playlists/${id}`, {
    method: 'DELETE',
    headers: authHeaders(),
  })
  if (!res.ok) throw new Error(await parseError(res))
}

export async function removeLibrarySong(songId: string): Promise<void> {
  const res = await fetch(`/api/library/songs/${songId}`, {
    method: 'DELETE',
    headers: authHeaders(),
  })
  if (!res.ok) throw new Error(await parseError(res))
}

export async function addSongToPlaylist(playlistId: string, songId: string): Promise<void> {
  const res = await fetch(`/api/playlists/${playlistId}/songs`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ song_id: songId }),
  })
  if (!res.ok) throw new Error(await parseError(res))
}

export async function removeSongFromPlaylist(playlistId: string, songId: string): Promise<void> {
  const res = await fetch(`/api/playlists/${playlistId}/songs/${songId}`, {
    method: 'DELETE',
    headers: authHeaders(),
  })
  if (!res.ok) throw new Error(await parseError(res))
}
