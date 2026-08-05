import { useRef, useState, type DragEvent } from 'react'
import type { SeparationMode } from '../api'

type Props = {
  mode: SeparationMode
  onModeChange: (mode: SeparationMode) => void
  onUpload: (file: File) => void
  busy: boolean
}

const ACCEPT = '.mp3,.wav,.flac,.m4a,.ogg,.aac,.wma,audio/*'

export function UploadHero({ mode, onModeChange, onUpload, busy }: Props) {
  const inputRef = useRef<HTMLInputElement>(null)
  const [dragover, setDragover] = useState(false)
  const [picked, setPicked] = useState<File | null>(null)

  const takeFile = (file: File | undefined | null) => {
    if (!file) return
    setPicked(file)
  }

  const onDrop = (e: DragEvent) => {
    e.preventDefault()
    setDragover(false)
    takeFile(e.dataTransfer.files?.[0])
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
          Drop in a song, pull out the voice you need, and practice with a mixer built for
          learning — solo vocals, karaoke backing, or a full stem mix.
        </p>
      </div>

      <div className="upload-panel">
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
              : 'MP3, WAV, FLAC, M4A up to 80 MB'}
          </span>
        </div>

        <div className="mode-row" role="radiogroup" aria-label="Separation mode">
          <button
            type="button"
            className={`mode-chip${mode === 'two_stems' ? ' active' : ''}`}
            onClick={() => onModeChange('two_stems')}
            aria-pressed={mode === 'two_stems'}
          >
            Vocals + instrumental
            <small>Best for learning a vocal line</small>
          </button>
          <button
            type="button"
            className={`mode-chip${mode === 'four_stems' ? ' active' : ''}`}
            onClick={() => onModeChange('four_stems')}
            aria-pressed={mode === 'four_stems'}
          >
            Four stems
            <small>Vocals, drums, bass, other</small>
          </button>
        </div>

        <button
          type="button"
          className="primary-btn"
          disabled={!picked || busy}
          onClick={() => picked && onUpload(picked)}
        >
          {busy ? 'Uploading…' : 'Split & practice'}
        </button>
      </div>
    </section>
  )
}
