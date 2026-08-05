import { useRef, useState, type DragEvent, type FormEvent } from 'react'
import type { SeparationMode } from '../api'

type SourceTab = 'file' | 'youtube'

type Props = {
  mode: SeparationMode
  onModeChange: (mode: SeparationMode) => void
  onUpload: (file: File) => void
  onYoutube: (url: string) => void
  busy: boolean
}

const ACCEPT = '.mp3,.wav,.flac,.m4a,.ogg,.aac,.wma,audio/*'

export function UploadHero({ mode, onModeChange, onUpload, onYoutube, busy }: Props) {
  const inputRef = useRef<HTMLInputElement>(null)
  const [tab, setTab] = useState<SourceTab>('youtube')
  const [dragover, setDragover] = useState(false)
  const [picked, setPicked] = useState<File | null>(null)
  const [youtubeUrl, setYoutubeUrl] = useState('')

  const takeFile = (file: File | undefined | null) => {
    if (!file) return
    setPicked(file)
    setTab('file')
  }

  const onDrop = (e: DragEvent) => {
    e.preventDefault()
    setDragover(false)
    takeFile(e.dataTransfer.files?.[0])
  }

  const canSubmit =
    tab === 'file' ? Boolean(picked) : youtubeUrl.trim().length > 8

  const submit = (e?: FormEvent) => {
    e?.preventDefault()
    if (busy || !canSubmit) return
    if (tab === 'file' && picked) onUpload(picked)
    if (tab === 'youtube') onYoutube(youtubeUrl.trim())
  }

  return (
    <section className="hero">
      <div className="hero-copy">
        <h1>
          Vocal
          <br />
          <em>Splits</em>
        </h1>
        <p>
          Drop in a song or paste a YouTube link, then pull apart the harmony parts you need to
          learn — solo your line, mute the lead, or practice against the instrumental.
        </p>
      </div>

      <form className="upload-panel" onSubmit={submit}>
        <div className="source-tabs" role="tablist" aria-label="Song source">
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'youtube'}
            className={`source-tab${tab === 'youtube' ? ' active' : ''}`}
            onClick={() => setTab('youtube')}
          >
            YouTube link
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'file'}
            className={`source-tab${tab === 'file' ? ' active' : ''}`}
            onClick={() => setTab('file')}
          >
            Upload file
          </button>
        </div>

        {tab === 'youtube' ? (
          <div className="youtube-panel">
            <label className="youtube-label" htmlFor="youtube-url">
              YouTube URL
            </label>
            <input
              id="youtube-url"
              className="youtube-input"
              type="url"
              inputMode="url"
              placeholder="https://www.youtube.com/watch?v=…"
              value={youtubeUrl}
              disabled={busy}
              onChange={(e) => setYoutubeUrl(e.target.value)}
              autoComplete="off"
            />
            <p className="youtube-hint">
              Works with YouTube and YouTube Music (clips up to 15 minutes). Choose{" "}
              <strong>Harmony parts</strong> to split stacked singers into lead / soprano / alto /
              tenor / bass. Results vary by mix — a cappella and clear stacks work best. If YouTube
              blocks the download on your server, set <code>VOCAL_SPLITS_YT_COOKIES</code>.
            </p>
          </div>
        ) : (
          <div
            className={`dropzone${dragover ? ' dragover' : ''}`}
            onDragOver={(e) => {
              e.preventDefault()
              setDragover(true)
            }}
            onDragLeave={() => setDragover(false)}
            onDrop={onDrop}
          >
            <input
              ref={inputRef}
              type="file"
              accept={ACCEPT}
              disabled={busy}
              onChange={(e) => takeFile(e.target.files?.[0])}
            />
            <strong>{picked ? picked.name : 'Drop a song here'}</strong>
            <span>
              {picked
                ? `${(picked.size / (1024 * 1024)).toFixed(1)} MB — ready to split`
                : 'MP3, WAV, FLAC, M4A up to 120 MB. Long songs take several minutes.'}
            </span>
          </div>
        )}

        <div className="mode-row" role="radiogroup" aria-label="Separation mode">
          <button
            type="button"
            className={`mode-chip${mode === 'harmony_parts' ? ' active' : ''}`}
            onClick={() => onModeChange('harmony_parts')}
            aria-pressed={mode === 'harmony_parts'}
          >
            Harmony parts
            <small>Lead, soprano, alto, tenor, bass</small>
          </button>
          <button
            type="button"
            className={`mode-chip${mode === 'two_stems' ? ' active' : ''}`}
            onClick={() => onModeChange('two_stems')}
            aria-pressed={mode === 'two_stems'}
          >
            Vocals + instrumental
            <small>One vocal track vs the band</small>
          </button>
          <button
            type="button"
            className={`mode-chip${mode === 'four_stems' ? ' active' : ''}`}
            onClick={() => onModeChange('four_stems')}
            aria-pressed={mode === 'four_stems'}
          >
            Band stems
            <small>Vocals, drums, bass, other</small>
          </button>
        </div>

        <button type="submit" className="primary-btn" disabled={!canSubmit || busy}>
          {busy ? 'Starting…' : tab === 'youtube' ? 'Split from YouTube' : 'Split & practice'}
        </button>
      </form>
    </section>
  )
}
