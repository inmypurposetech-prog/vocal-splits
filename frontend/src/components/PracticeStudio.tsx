import { useEffect, useMemo, useRef, useState } from 'react'
import WaveSurfer from 'wavesurfer.js'
import { getToken, type SeparationMode, type StemInfo } from '../api'
import { stemColor } from '../stemColors'

type Props = {
  title: string
  stems: StemInfo[]
  mode: SeparationMode
}

type StemState = {
  name: string
  label: string
  url: string
  volume: number
  muted: boolean
  solo: boolean
}

function authHeaders(): HeadersInit {
  const token = getToken()
  return token ? { Authorization: `Bearer ${token}` } : {}
}

function formatTime(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds < 0) return '0:00'
  const m = Math.floor(seconds / 60)
  const s = Math.floor(seconds % 60)
  return `${m}:${s.toString().padStart(2, '0')}`
}

export function PracticeStudio({ title, stems, mode }: Props) {
  const [stemStates, setStemStates] = useState<StemState[]>(() =>
    stems.map((s) => ({
      name: s.name,
      label: s.label,
      url: s.url,
      volume: 1,
      muted: false,
      solo: false,
    })),
  )
  const [playing, setPlaying] = useState(false)
  const [currentTime, setCurrentTime] = useState(0)
  const [duration, setDuration] = useState(0)
  const [rate, setRate] = useState(1)
  const [loopOn, setLoopOn] = useState(false)
  const [ready, setReady] = useState(false)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [preset, setPreset] = useState<'custom' | 'vocals' | 'karaoke' | 'full'>('full')

  const waveRef = useRef<HTMLDivElement>(null)
  const wsRef = useRef<WaveSurfer | null>(null)
  const ctxRef = useRef<AudioContext | null>(null)
  const buffersRef = useRef<Map<string, AudioBuffer>>(new Map())
  const gainsRef = useRef<Map<string, GainNode>>(new Map())
  const sourcesRef = useRef<Map<string, AudioBufferSourceNode>>(new Map())
  const masterRef = useRef<GainNode | null>(null)
  const playOriginRef = useRef(0)
  const offsetRef = useRef(0)
  const playingRef = useRef(false)
  const rateRef = useRef(1)
  const loopOnRef = useRef(false)
  const durationRef = useRef(0)
  const stemStatesRef = useRef(stemStates)
  const rafRef = useRef<number | null>(null)
  const seekToRef = useRef<(time: number) => void>(() => {})

  stemStatesRef.current = stemStates
  rateRef.current = rate
  loopOnRef.current = loopOn

  const waveUrl = useMemo(() => {
    const vocals = stems.find((s) => s.name === 'vocals')
    return (vocals ?? stems[0])?.url
  }, [stems])

  // Load audio buffers + waveform
  useEffect(() => {
    let cancelled = false
    let waveObjectUrl: string | null = null
    const ctx = new AudioContext()
    ctxRef.current = ctx
    const master = ctx.createGain()
    master.connect(ctx.destination)
    masterRef.current = master

    const load = async () => {
      try {
        const entries = await Promise.all(
          stems.map(async (stem) => {
            const res = await fetch(stem.url, { headers: authHeaders() })
            if (!res.ok) throw new Error(`Failed to load ${stem.label}`)
            const raw = await res.arrayBuffer()
            const buffer = await ctx.decodeAudioData(raw.slice(0))
            return [stem.name, buffer, raw] as const
          }),
        )
        if (cancelled) return
        buffersRef.current = new Map(entries.map(([name, buffer]) => [name, buffer]))
        const maxDur = Math.max(...entries.map(([, b]) => b.duration))
        durationRef.current = maxDur
        setDuration(maxDur)

        for (const [name] of entries) {
          const gain = ctx.createGain()
          gain.connect(master)
          gainsRef.current.set(name, gain)
        }

        if (waveRef.current && waveUrl) {
          const preferredName = (stems.find((s) => s.name === 'vocals') ?? stems[0])?.name
          const waveStem = entries.find(([name]) => name === preferredName) ?? entries[0]
          waveObjectUrl = URL.createObjectURL(new Blob([waveStem[2]], { type: 'audio/wav' }))
          const ws = WaveSurfer.create({
            container: waveRef.current,
            height: 96,
            waveColor: 'rgba(143, 191, 176, 0.45)',
            progressColor: '#e9a319',
            cursorColor: '#f3efe6',
            barWidth: 2,
            barGap: 2,
            barRadius: 2,
            url: waveObjectUrl,
            interact: true,
            dragToSeek: true,
          })
          wsRef.current = ws
          ws.setVolume(0)
          ws.on('interaction', (t: number) => {
            seekToRef.current(t)
          })
          await new Promise<void>((resolve, reject) => {
            ws.once('ready', () => resolve())
            ws.once('error', (err) => reject(err))
          })
        }

        if (!cancelled) setReady(true)
      } catch (err) {
        if (!cancelled) {
          setLoadError(err instanceof Error ? err.message : 'Could not load stems')
        }
      }
    }

    void load()

    return () => {
      cancelled = true
      stopSources()
      if (rafRef.current != null) cancelAnimationFrame(rafRef.current)
      wsRef.current?.destroy()
      wsRef.current = null
      if (waveObjectUrl) URL.revokeObjectURL(waveObjectUrl)
      void ctx.close()
      ctxRef.current = null
      buffersRef.current.clear()
      gainsRef.current.clear()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stems, waveUrl])

  // Keep gain nodes in sync with mute/solo/volume
  useEffect(() => {
    const anySolo = stemStates.some((s) => s.solo)
    for (const stem of stemStates) {
      const gain = gainsRef.current.get(stem.name)
      if (!gain) continue
      const audible = !stem.muted && (!anySolo || stem.solo)
      gain.gain.value = audible ? stem.volume : 0
    }
  }, [stemStates])

  const stopSources = () => {
    for (const src of sourcesRef.current.values()) {
      try {
        src.stop()
      } catch {
        /* already stopped */
      }
      try {
        src.disconnect()
      } catch {
        /* noop */
      }
    }
    sourcesRef.current.clear()
  }

  const getPosition = () => {
    const ctx = ctxRef.current
    if (!ctx || !playingRef.current) return offsetRef.current
    const elapsed = (ctx.currentTime - playOriginRef.current) * rateRef.current
    return offsetRef.current + elapsed
  }

  const tick = () => {
    if (!playingRef.current) return
    let pos = getPosition()
    const dur = durationRef.current

    if (loopOnRef.current && pos >= dur) {
      seekTo(0)
      startFrom(0)
      pos = 0
    } else if (pos >= dur) {
      pausePlayback()
      offsetRef.current = dur
      setCurrentTime(dur)
      wsRef.current?.setTime(dur)
      return
    }

    setCurrentTime(pos)
    if (wsRef.current && dur > 0) {
      wsRef.current.setTime(Math.min(pos, dur))
    }
    rafRef.current = requestAnimationFrame(tick)
  }

  const startFrom = (offset: number) => {
    const ctx = ctxRef.current
    if (!ctx) return
    stopSources()
    void ctx.resume()

    const dur = durationRef.current
    const startAt = Math.max(0, Math.min(offset, dur))
    offsetRef.current = startAt
    playOriginRef.current = ctx.currentTime
    playingRef.current = true
    setPlaying(true)

    for (const [name, buffer] of buffersRef.current) {
      const gain = gainsRef.current.get(name)
      if (!gain) continue
      const src = ctx.createBufferSource()
      src.buffer = buffer
      src.playbackRate.value = rateRef.current
      src.connect(gain)
      const remaining = Math.max(0, buffer.duration - startAt)
      if (remaining <= 0) continue
      src.start(0, startAt)
      sourcesRef.current.set(name, src)
    }

    if (rafRef.current != null) cancelAnimationFrame(rafRef.current)
    rafRef.current = requestAnimationFrame(tick)
  }

  const pausePlayback = () => {
    if (playingRef.current) {
      offsetRef.current = getPosition()
    }
    playingRef.current = false
    setPlaying(false)
    stopSources()
    if (rafRef.current != null) {
      cancelAnimationFrame(rafRef.current)
      rafRef.current = null
    }
  }

  const seekTo = (time: number) => {
    const dur = durationRef.current
    const clamped = Math.max(0, Math.min(time, dur))
    offsetRef.current = clamped
    setCurrentTime(clamped)
    if (wsRef.current && dur > 0) {
      wsRef.current.setTime(clamped)
    }
    if (playingRef.current) {
      startFrom(clamped)
    }
  }
  seekToRef.current = seekTo

  const togglePlay = () => {
    if (!ready) return
    if (playingRef.current) {
      pausePlayback()
    } else {
      const pos = offsetRef.current >= durationRef.current ? 0 : offsetRef.current
      startFrom(pos)
    }
  }

  const onRateChange = (next: number) => {
    setRate(next)
    rateRef.current = next
    if (playingRef.current) {
      const pos = getPosition()
      startFrom(pos)
    }
  }

  const updateStem = (name: string, patch: Partial<StemState>) => {
    setPreset('custom')
    setStemStates((prev) => prev.map((s) => (s.name === name ? { ...s, ...patch } : s)))
  }

  const applyPreset = (name: 'vocals' | 'karaoke' | 'full') => {
    setPreset(name)
    setStemStates((prev) =>
      prev.map((s) => {
        if (name === 'full') {
          return { ...s, muted: false, solo: false, volume: 1 }
        }
        if (name === 'vocals') {
          const isVocals = s.name === 'vocals'
          return { ...s, muted: !isVocals, solo: isVocals, volume: 1 }
        }
        // karaoke — mute vocals
        const isVocals = s.name === 'vocals'
        return { ...s, muted: isVocals, solo: false, volume: isVocals ? 0 : 1 }
      }),
    )
  }

  return (
    <section className="studio">
      <div className="studio-header">
        <div>
          <h2>{title}</h2>
          <p>
            {mode === 'two_stems'
              ? 'Focus on the vocal line, or flip to karaoke backing.'
              : 'Solo any stem and dial in the mix you need to learn.'}
          </p>
        </div>
        <div className="preset-row">
          <button
            type="button"
            className={`preset-btn${preset === 'vocals' ? ' active' : ''}`}
            onClick={() => applyPreset('vocals')}
          >
            Vocals only
          </button>
          <button
            type="button"
            className={`preset-btn${preset === 'karaoke' ? ' active' : ''}`}
            onClick={() => applyPreset('karaoke')}
          >
            Karaoke
          </button>
          <button
            type="button"
            className={`preset-btn${preset === 'full' ? ' active' : ''}`}
            onClick={() => applyPreset('full')}
          >
            Full mix
          </button>
        </div>
      </div>

      {loadError && <div className="error-banner">{loadError}</div>}

      <div className="transport">
        <div className="waveform" ref={waveRef} />
        <div className="transport-controls">
          <button
            type="button"
            className="play-btn"
            onClick={togglePlay}
            disabled={!ready}
            aria-label={playing ? 'Pause' : 'Play'}
          >
            {playing ? '❚❚' : '▶'}
          </button>
          <span className="time-readout">
            {formatTime(currentTime)} / {formatTime(duration)}
          </span>
          <label className="slider-group">
            Speed
            <input
              type="range"
              min={0.5}
              max={1.25}
              step={0.05}
              value={rate}
              onChange={(e) => onRateChange(Number(e.target.value))}
            />
            <span>{rate.toFixed(2)}×</span>
          </label>
          <button
            type="button"
            className={`preset-btn loop-toggle${loopOn ? ' active' : ''}`}
            onClick={() => setLoopOn((v) => !v)}
          >
            {loopOn ? 'Loop on' : 'Loop off'}
          </button>
        </div>
      </div>

      <div className="stems-grid">
        {stemStates.map((stem) => {
          const anySolo = stemStates.some((s) => s.solo)
          const audible = !stem.muted && (!anySolo || stem.solo)
          return (
            <div
              key={stem.name}
              className={`stem-row${audible ? ' active' : ''}${stem.muted ? ' muted' : ''}`}
            >
              <div className="stem-meta">
                <div className="stem-title">
                  <span className="stem-dot" style={{ background: stemColor(stem.name) }} />
                  {stem.label}
                </div>
                <input
                  className="stem-volume"
                  type="range"
                  min={0}
                  max={1}
                  step={0.01}
                  value={stem.volume}
                  onChange={(e) => updateStem(stem.name, { volume: Number(e.target.value) })}
                  aria-label={`${stem.label} volume`}
                />
              </div>
              <div className="stem-actions">
                <button
                  type="button"
                  className={stem.solo ? 'on' : ''}
                  onClick={() => updateStem(stem.name, { solo: !stem.solo })}
                >
                  Solo
                </button>
                <button
                  type="button"
                  className={stem.muted ? 'on' : ''}
                  onClick={() => updateStem(stem.name, { muted: !stem.muted })}
                >
                  Mute
                </button>
              </div>
            </div>
          )
        })}
      </div>

      <div className="download-row">
        {stems.map((stem) => (
          <button
            key={stem.name}
            type="button"
            className="download-chip"
            onClick={() => {
              void (async () => {
                const res = await fetch(stem.url, { headers: authHeaders() })
                if (!res.ok) return
                const blob = await res.blob()
                const href = URL.createObjectURL(blob)
                const a = document.createElement('a')
                a.href = href
                a.download = `${stem.name}.wav`
                a.click()
                URL.revokeObjectURL(href)
              })()
            }}
          >
            Download {stem.label}
          </button>
        ))}
      </div>
    </section>
  )
}
