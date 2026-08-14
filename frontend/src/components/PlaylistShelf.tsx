import { useEffect, useState } from 'react'
import type { Playlist, PlaylistDetail, Song } from '../api'

type Props = {
  playlists: Playlist[]
  activePlaylist: PlaylistDetail | null
  loading: boolean
  onSelectPlaylist: (id: string) => void
  onCreatePlaylist: (name: string) => Promise<void>
  onDeletePlaylist: (id: string) => Promise<void>
  onOpenSong: (song: Song) => void
  onRemoveSong: (song: Song) => Promise<void>
}

export function PlaylistShelf({
  playlists,
  activePlaylist,
  loading,
  onSelectPlaylist,
  onCreatePlaylist,
  onDeletePlaylist,
  onOpenSong,
  onRemoveSong,
}: Props) {
  const [newName, setNewName] = useState('')
  const [creating, setCreating] = useState(false)
  const [busySong, setBusySong] = useState<string | null>(null)

  useEffect(() => {
    if (!activePlaylist && playlists[0]) onSelectPlaylist(playlists[0].id)
  }, [activePlaylist, playlists, onSelectPlaylist])

  const create = async () => {
    const name = newName.trim()
    if (!name) return
    setCreating(true)
    try {
      await onCreatePlaylist(name)
      setNewName('')
    } finally {
      setCreating(false)
    }
  }

  return (
    <section className="playlist-shelf" aria-label="Your playlists">
      <div className="playlist-shelf-head">
        <h2>Your playlists</h2>
        <p>Separated songs stay here when you sign back in.</p>
      </div>

      <div className="playlist-tabs" role="tablist" aria-label="Playlists">
        {playlists.map((p) => (
          <button
            key={p.id}
            type="button"
            role="tab"
            aria-selected={activePlaylist?.id === p.id}
            className={`playlist-tab${activePlaylist?.id === p.id ? ' active' : ''}`}
            onClick={() => onSelectPlaylist(p.id)}
          >
            {p.name}
            <small>{p.song_count}</small>
          </button>
        ))}
      </div>

      <div className="playlist-create">
        <input
          value={newName}
          onChange={(e) => setNewName(e.target.value)}
          placeholder="New playlist name"
          aria-label="New playlist name"
          onKeyDown={(e) => {
            if (e.key === 'Enter') void create()
          }}
        />
        <button type="button" className="ghost-btn" disabled={creating || !newName.trim()} onClick={() => void create()}>
          Add playlist
        </button>
        {activePlaylist && playlists.length > 1 && (
          <button
            type="button"
            className="ghost-btn danger-ghost"
            onClick={() => void onDeletePlaylist(activePlaylist.id)}
          >
            Delete playlist
          </button>
        )}
      </div>

      {loading && <p className="playlist-empty">Loading…</p>}

      {!loading && activePlaylist && activePlaylist.songs.length === 0 && (
        <p className="playlist-empty">No songs yet — split a track while signed in and it lands here.</p>
      )}

      {!loading && activePlaylist && activePlaylist.songs.length > 0 && (
        <ul className="playlist-songs">
          {activePlaylist.songs.map((song) => (
            <li key={song.id}>
              <button type="button" className="playlist-song" onClick={() => onOpenSong(song)}>
                <span className="playlist-song-title">{song.title}</span>
                <span className="playlist-song-meta">
                  {song.mode === 'four_stems' ? 'Four stems' : 'Vocals + instrumental'}
                  {song.status !== 'ready' ? ` · ${song.status}` : ''}
                </span>
              </button>
              <button
                type="button"
                className="ghost-btn danger-ghost"
                disabled={busySong === song.id}
                onClick={() => {
                  setBusySong(song.id)
                  void onRemoveSong(song).finally(() => setBusySong(null))
                }}
              >
                Remove
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
