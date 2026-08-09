# Vocal Splits

Practice any song by splitting it into the voices and parts you need to focus on.

Upload a track, let [Demucs](https://github.com/facebookresearch/demucs) separate it, then solo vocals, mute the singer for karaoke, or mix drums / bass / other stems while you learn.

## Features

- **Vocals + instrumental** — fastest path for learning a vocal line
- **Four stems** — vocals, drums, bass, and other
- Solo / mute / volume per stem
- Playback speed control and loop
- Download each stem as WAV
- **Accounts & playlists** — sign in to keep separated songs and reopen them later

## Quick start

### Backend

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install torch torchaudio --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

Or: `bash backend/start.sh`

### Frontend

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:5173 — the Vite dev server proxies `/api` to the backend.

### Production-style (single server)

```bash
cd frontend && npm run build
cd ../backend && source .venv/bin/activate
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

The API serves the built frontend from `frontend/dist` when it exists.

## Accounts & playlists

Create an account from **Sign in** in the header. While signed in:

1. Every successful split is saved to your default **My Songs** playlist.
2. You can create additional playlists and reopen any saved song into the practice studio.
3. Removing a song from your library deletes its stems from the server.

Sessions last 30 days (token stored in the browser). User data lives in `data/vocal_splits.db` (SQLite).

Guests can still split and practice; those sessions are ephemeral unless you sign in.

## How it works

1. You upload an audio file (MP3, WAV, FLAC, M4A, …).
2. The backend runs Meta’s **htdemucs** model and writes stem WAVs.
3. The practice studio loads every stem into the Web Audio API so you can mix in sync.

First separation downloads the Demucs model weights (~80 MB). CPU separation of a 3–4 minute song usually takes a few minutes.

## API

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/api/auth/register` | Create account |
| `POST` | `/api/auth/login` | Sign in |
| `POST` | `/api/auth/logout` | Sign out |
| `GET` | `/api/auth/me` | Current user |
| `GET` | `/api/playlists` | List playlists |
| `POST` | `/api/playlists` | Create playlist |
| `GET` | `/api/playlists/{id}` | Playlist + songs |
| `DELETE` | `/api/playlists/{id}` | Delete playlist |
| `GET` | `/api/library/songs` | All saved songs |
| `DELETE` | `/api/library/songs/{id}` | Remove saved song + stems |
| `POST` | `/api/jobs?mode=two_stems\|four_stems` | Upload audio, start separation |
| `GET` | `/api/jobs/{id}` | Job status / stem list |
| `GET` | `/api/jobs/{id}/stems/{name}` | Download a stem WAV |
| `DELETE` | `/api/jobs/{id}` | Remove ephemeral upload + stems |

Authenticated requests send `Authorization: Bearer <token>`.

## Note on “voices”

Demucs isolates the **vocal track** from the band (and can further split instruments). It does not split stacked harmony parts into separate singers (soprano / alto / tenor / bass). For that, you would need a multi-track recording or a specialized choir model. For most song-learning, vocals-only and karaoke modes are what you want.
