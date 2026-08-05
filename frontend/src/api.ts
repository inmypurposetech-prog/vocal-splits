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
  return `Request failed (${res.status})`
}

export async function createJob(file: File, mode: SeparationMode): Promise<Job> {
  const body = new FormData()
  body.append('file', file)
  const res = await fetch(`/api/jobs?mode=${encodeURIComponent(mode)}`, {
    method: 'POST',
    body,
  })
  if (!res.ok) throw new Error(await readError(res))
  return res.json()
}

export async function createYoutubeJob(url: string, mode: SeparationMode): Promise<Job> {
  const res = await fetch('/api/jobs/youtube', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ url, mode }),
  })
  if (!res.ok) throw new Error(await readError(res))
  return res.json()
}

export async function getJob(id: string): Promise<Job> {
  const res = await fetch(`/api/jobs/${id}`)
  if (!res.ok) {
    throw new Error(`Could not load job (${res.status})`)
  }
  return res.json()
}

export async function deleteJob(id: string): Promise<void> {
  await fetch(`/api/jobs/${id}`, { method: 'DELETE' })
}
