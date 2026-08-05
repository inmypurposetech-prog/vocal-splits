import { useEffect, useMemo, useRef, useState } from 'react'
import WaveSurfer from 'wavesurfer.js'
import type { SeparationMode, StemInfo } from '../api'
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
  const [preset, setPreset] = useState<'custom' | string>('full')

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
    const preferred = ['lead_vocal', 'soprano', 'vocals', 'alto', 'tenor', 'bass']
    for (const name of preferred) {
      const hit = stems.find((s) => s.name === name)
      if (hit) return hit.url
    }
    return stems[0]?.url
  }, [stems])

  const isHarmony = mode === 'harmony_parts'

  // Load audio buffers + waveform
  useEffect(() => {
    let cancelled = false
    const ctx = new AudioContext()
    ctxRef.current = ctx
    const master = ctx.createGain()
    master.connect(ctx.destination)
    masterRef.current = master

    const load = async () => {
      try {
        const entries = await Promise.all(
          stems.map(async (stem) => {
            const res = await fetch(stem.url)
            if (!res.ok) throw new Error(`Failed to load ${stem.label}`)
            const raw = await res.arrayBuffer()
            const buffer = await ctx.decodeAudioData(raw.slice(0))
            return [stem.name, buffer] as const
          }),
        )
        if (cancelled) return
        buffersRef.current = new Map(entries)
        const maxDur = Math.max(...entries.map(([, b]) => b.duration))
        durationRef.current = maxDur
        setDuration(maxDur)

        for (const [name] of entries) {
          const gain = ctx.createGain()
          gain.connect(master)
          gainsRef.current.set(name, gain)
        }

        if (waveRef.current && waveUrl) {
          const ws = WaveSurfer.create({
            container: waveRef.current,
            height: 96,
            waveColor: 'rgba(143, 191, 176, 0.45)',
            progressColor: '#e9a319',
            cursorColor: '#f3efe6',
            barWidth: 2,
            barGap: 2,
            barRadius: 2,
            url: waveUrl,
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

  const applyPreset = (name: string) => {
    setPreset(name)
    const harmonyParts = new Set([
      'lead_vocal',
      'soprano',
      'alto',
      'tenor',
      'bass',
      'vocal_percussion',
    ])

    setStemStates((prev) =>
      prev.map((s) => {
        if (name === 'full') {
          return { ...s, muted: false, solo: false, volume: 1 }
        }
        if (name === 'karaoke') {
          const isVoice = s.name === 'vocals' || harmonyParts.has(s.name)
          return { ...s, muted: isVoice, solo: false, volume: isVoice ? 0 : 1 }
        }
        if (name === 'harmonies') {
          // All harmony parts, no instrumental / percussion
          const keep = ['soprano', 'alto', 'tenor', 'bass', 'lead_vocal'].includes(s.name)
          return { ...s, muted: !keep, solo: false, volume: keep ? 1 : 0 }
        }
        if (name === 'vocals') {
          const isVocals = s.name === 'vocals'
          return { ...s, muted: !isVocals, solo: isVocals, volume: 1 }
        }
        // Solo a specific part (lead_vocal, soprano, …)
        const match = s.name === name
        return { ...s, muted: !match, solo: match, volume: match ? 1 : 0 }
      }),
    )
  }

  return (
    <section className="studio">
      <div className="studio-header">
        <div>
          <h2>{title}</h2>
          <p>
            {isHarmony
              ? 'Solo the part you are learning — lead, soprano, alto, tenor, or bass.'
              : mode === 'two_stems'
                ? 'Focus on the vocal line, or flip to karaoke backing.'
                : 'Solo any stem and dial in the mix you need to learn.'}
          </p>
        </div>
        <div className="preset-row">
          {isHarmony ? (
            <>
              {(['lead_vocal', 'soprano', 'alto', 'tenor', 'bass'] as const).map((part) => {
                const label =
                  part === 'lead_vocal'
                    ? 'Lead'
                    : part.charAt(0).toUpperCase() + part.slice(1)
                const available = stemStates.some((s) => s.name === part)
                if (!available) return null
                return (
                  <button
                    key={part}
                    type="button"
                    className={`preset-btn${preset === part ? ' active' : ''}`}
                    onClick={() => applyPreset(part)}
                  >
                    {label}
                  </button>
                )
              })}
              <button
                type="button"
                className={`preset-btn${preset === 'harmonies' ? ' active' : ''}`}
                onClick={() => applyPreset('harmonies')}
              >
                All parts
              </button>
              <button
                type="button"
                className={`preset-btn${preset === 'karaoke' ? ' active' : ''}`}
                onClick={() => applyPreset('karaoke')}
              >
                Instrumental
              </button>
              <button
                type="button"
                className={`preset-btn${preset === 'full' ? ' active' : ''}`}
                onClick={() => applyPreset('full')}
              >
                Full mix
              </button>
            </>
          ) : (
            <>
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
            </>
          )}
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
          <a
            key={stem.name}
            className="download-chip"
            href={stem.url}
            download={`${stem.name}.wav`}
          >
            Download {stem.label}
          </a>
        ))}
      </div>
    </section>
  )
}
