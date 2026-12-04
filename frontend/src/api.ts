export type JobStatus = 'queued' | 'processing' | 'ready' | 'error'

export type StemInfo = {
  name: string
  label: string
  url: string
}

export type SeparationMode = 'two_stems' | 'four_stems' | 'harmony_parts'

export type Job = {
  id: string
  status: JobStatus
  progress: number
  message: string
  filename: string | null
  mode: SeparationMode | null
  stems: StemInfo[]
  error: string | null
  source_type?: string | null
}

async function readError(res: Response): Promise<string> {
  const detail = await res.json().catch(() => null)
  if (typeof detail?.detail === 'string') return detail.detail
  if (res.status === 413) return 'File too large for the demo tunnel — try a smaller/compressed MP3'
  if (res.status === 502 || res.status === 503 || res.status === 504) {
    return 'Temporary connection issue — please retry in a moment'
  }
  return `Request failed (${res.status})`
}

async function fetchWithRetry(
  input: RequestInfo | URL,
  init?: RequestInit,
  retries = 3,
): Promise<Response> {
  let lastError: unknown
  for (let attempt = 0; attempt <= retries; attempt++) {
    try {
      const res = await fetch(input, init)
      if (res.status >= 500 && attempt < retries) {
        await new Promise((r) => setTimeout(r, 800 * (attempt + 1)))
        continue
      }
      return res
    } catch (err) {
      lastError = err
      if (attempt >= retries) break
      await new Promise((r) => setTimeout(r, 800 * (attempt + 1)))
    }
  }
  throw lastError instanceof Error ? lastError : new Error('Network request failed')
}

export async function createJob(file: File, mode: SeparationMode): Promise<Job> {
  const body = new FormData()
  body.append('file', file)
  const res = await fetchWithRetry(
    `/api/jobs?mode=${encodeURIComponent(mode)}`,
    { method: 'POST', body },
    2,
  )
  if (!res.ok) throw new Error(await readError(res))
  return res.json()
}

export async function createYoutubeJob(url: string, mode: SeparationMode): Promise<Job> {
  const res = await fetchWithRetry(
    '/api/jobs/youtube',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url, mode }),
    },
    2,
  )
  if (!res.ok) throw new Error(await readError(res))
  return res.json()
}

export async function getJob(id: string): Promise<Job> {
  const res = await fetchWithRetry(`/api/jobs/${id}`, undefined, 4)
  if (!res.ok) {
    throw new Error(await readError(res))
  }
  return res.json()
}

export async function deleteJob(id: string): Promise<void> {
  await fetch(`/api/jobs/${id}`, { method: 'DELETE' })
}
