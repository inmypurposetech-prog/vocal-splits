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
}

export async function createJob(file: File, mode: SeparationMode): Promise<Job> {
  const body = new FormData()
  body.append('file', file)
  const res = await fetch(`/api/jobs?mode=${encodeURIComponent(mode)}`, {
    method: 'POST',
    body,
  })
  if (!res.ok) {
    const detail = await res.json().catch(() => null)
    throw new Error(detail?.detail ?? `Upload failed (${res.status})`)
  }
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
