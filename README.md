# Vocal Splits

Practice any song by splitting it into the voices and parts you need to focus on.

Upload a track, let [Demucs](https://github.com/facebookresearch/demucs) separate it, then solo vocals, mute the singer for karaoke, or mix drums / bass / other stems while you learn.

## Features

- **YouTube link or file upload** — paste a YouTube / YouTube Music URL, or drop MP3 / WAV / FLAC / M4A
- **Vocals + instrumental** — fastest path for learning a vocal line
- **Four stems** — vocals, drums, bass, and other
- Solo / mute / volume per stem
- Playback speed control and loop
- Download each stem as WAV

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

## How it works

1. You paste a YouTube link or upload an audio file.
2. For YouTube, the backend downloads audio with [yt-dlp](https://github.com/yt-dlp/yt-dlp) (clips up to 15 minutes).
3. The backend runs Meta’s **htdemucs** model and writes stem WAVs.
4. The practice studio loads every stem into the Web Audio API so you can mix in sync.

First separation downloads the Demucs model weights (~80 MB). CPU separation of a 3–4 minute song usually takes a few minutes.

## API

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/api/jobs?mode=two_stems\|four_stems` | Upload audio, start separation |
| `POST` | `/api/jobs/youtube` | JSON `{ "url", "mode" }` — download YouTube audio, then separate |
| `GET` | `/api/jobs/{id}` | Job status / stem list |
| `GET` | `/api/jobs/{id}/stems/{name}` | Download a stem WAV |
| `DELETE` | `/api/jobs/{id}` | Remove upload + stems |

## Note on “voices”

Demucs isolates the **vocal track** from the band (and can further split instruments). It does not split stacked harmony parts into separate singers (soprano / alto / tenor / bass). For that, you would need a multi-track recording or a specialized choir model. For most song-learning, vocals-only and karaoke modes are what you want.

## YouTube downloads

Paste a YouTube or YouTube Music link in the app. Audio is downloaded with yt-dlp (15 minute max).

Some hosts (especially cloud / datacenter IPs) get blocked by YouTube’s bot check. If that happens:

1. Export a `cookies.txt` while signed into YouTube ([yt-dlp cookies guide](https://github.com/yt-dlp/yt-dlp/wiki/Extractors#exporting-youtube-cookies))
2. Point the app at it:

```bash
export VOCAL_SPLITS_YT_COOKIES=/path/to/cookies.txt
```

Then restart the backend.
