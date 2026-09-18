# Banshee

> Voice OSINT Framework for AI Vishing Engagements

**Banshee** is a CLI tool for hunting publicly available audio of a target — podcasts, conference talks, earnings calls, interviews, and more. Built for red teamers and social engineers who need real voice samples to train or evaluate AI voice cloning models.

<br>

---

## Features

| Source | Description |
|--------|-------------|
| **YouTube** | Searches YouTube Data API v3 for videos featuring the target — general, conference-specific, and within the employer's channel |
| **Listen Notes** | Searches the Listen Notes podcast database for episodes mentioning the target |
| **Podcast Index** | Searches the Podcast Index (open database) for relevant episodes |
| **Internet Archive** | Searches archive.org for audio and video recordings — no API key needed |
| **SoundCloud** | Generates direct SoundCloud search links for manual review |
| **Google Dorks** | Generates targeted dork queries for conference recordings, earnings calls, and direct audio files |
| **Company Recon** | Enumerates employees via Hunter.io, scores each by vishing value, quick-scans for audio, and surfaces the top 5 targets with suggested pretexts |
| **Audio Download** | Downloads found audio via `yt-dlp` with automatic format selection |
| **Export Results** | Saves all found URLs and metadata to a timestamped text file |

<br>

---

## Installation

```bash
git clone https://github.com/reno777/Banshee.git
cd Banshee
pip3 install -r requirements.txt
```

> **Optional:** Install `ffmpeg` for audio extraction from video containers.
> - macOS: `brew install ffmpeg`
> - Debian/Ubuntu: `sudo apt install ffmpeg`

<br>

---

## API Keys

Banshee stores keys in `~/.banshee/config.json` — you only enter them once. Keys are prompted automatically the first time a source that needs one is used.

| Key | Source | Free Tier | Required For |
|-----|--------|-----------|-------------|
| `youtube_api_key` | [Google Cloud Console](https://console.cloud.google.com/) → APIs & Services → YouTube Data API v3 | 10,000 units/day | `--youtube` / `-a`, `-c` |
| `hunter_api_key` | [hunter.io/api-keys](https://hunter.io/api-keys) | 25 searches/month | `-c` (company recon) |
| `listen_notes_key` | [listennotes.com/api](https://www.listennotes.com/api/) | 10 req/hr on free tier | `--podcasts` / `-a` |
| `podcast_index_key` | [podcastindex.org/developer](https://api.podcastindex.org/) | Free, no hard limit | `--podcasts` / `-a` |
| `podcast_index_secret` | Same as above (paired with key) | Free | `--podcasts` / `-a` |

Internet Archive (`--archive`), SoundCloud (`--soundcloud`), and dork generation (`--dorks`) require **no API keys**.

<br>

---

## Usage

```
banshee.py [-h] [-t TARGET] [-e EMPLOYER] [-c COMPANY]
           [--youtube] [--podcasts] [--archive] [--dorks] [-a]
           [-d] [-o OUTPUT] [-q]
```

### Options

| Flag | Description |
|------|-------------|
| `-t`, `--target` | Full name of the individual target (e.g. `"Jane Doe"`) |
| `-e`, `--employer` | Target's employer or organization — narrows results |
| `-c`, `--company` | Run a company-wide sweep (searches for the org across all sources) |
| `--youtube` | Search YouTube only |
| `--podcasts` | Search Listen Notes and Podcast Index only |
| `--archive` | Search Internet Archive only |
| `--dorks` | Print Google dork queries only (no API calls) |
| `-a`, `--all` | Run all sources (default when `--target` is given with no source flag) |
| `-d`, `--download` | Download all found audio after search completes |
| `-o`, `--output` | Directory to save downloads and export file (default: current dir) |
| `-q`, `--quiet` | Suppress banners and non-result output |

<br>

### Examples

**Hunt a target across all sources:**
```bash
python3 banshee.py -t "Jane Doe" -e "Acme Corp"
```

**Search podcasts only and download results:**
```bash
python3 banshee.py -t "Jane Doe" -e "Acme Corp" --podcasts -d
```

**Generate dork queries for manual searching:**
```bash
python3 banshee.py -t "Jane Doe" -e "Acme Corp" --dorks
```

**Search YouTube only, save output to a specific folder:**
```bash
python3 banshee.py -t "Jane Doe" --youtube -o ~/Desktop/targets/janedoe
```

**Company recon — enumerate employees, rank targets, suggest pretexts:**
```bash
python3 banshee.py -c "Acme Corp"
```

**Quiet mode with download and export:**
```bash
python3 banshee.py -t "Jane Doe" -e "Acme Corp" -a -d -q -o ./output
```

<br>

---

## Output

- **Console:** Found URLs printed with source label as results come in.
- **Export file:** Saved automatically as `<target>_banshee_<timestamp>.txt` in the output directory.
- **Downloads:** Saved in `<target>_audio_<timestamp>/` inside the output directory. Format is best available audio (m4a/mp3/webm).

<br>

---

## Notes

- YouTube search requires the **YouTube Data API v3** enabled in your Google Cloud project. The free quota is generous for single-target hunts.
- Listen Notes free tier is rate-limited. Spread searches out or upgrade for bulk use.
- Podcast Index uses HMAC-SHA1 authentication — both the key and secret are required.
- Downloads use `yt-dlp` under the hood. If `ffmpeg` is not installed, audio may be saved in a container format (webm) rather than extracted.
- The `--dorks` flag generates queries only — copy them into Google, Bing, or any search engine manually.

<br>

---

## shriek.py — Speaker Isolation

> A banshee's shriek cuts through everything else. `shriek.py` isolates a single voice from many.

Once Banshee has found and downloaded raw audio, `shriek.py` uses AI speaker diarization to identify every speaker across a set of MP3 files and extract all segments belonging to your target — producing individual clips, a per-source merged file, and one final merged file across all inputs.

<br>

### Dependencies & Setup

**System dependency:**
```bash
# macOS
brew install ffmpeg

# Debian/Ubuntu
sudo apt install ffmpeg
```

**Python packages:**
```bash
pip install pyannote.audio pydub torch audioop-lts numpy
```

> `audioop-lts` is required on Python 3.13+ where the stdlib `audioop` module was removed.

**Optional — background music/noise removal:**
```bash
pip install demucs
```

> Only required if you use `--denoise`. See [Removing background music/noise](#removing-background-musicnoise) below.

**HuggingFace token** — required to download the diarization model:

1. Get a free token at [huggingface.co/settings/tokens](https://huggingface.co/settings/tokens)
2. Accept the model license agreements:
   - [pyannote/speaker-diarization-3.1](https://huggingface.co/pyannote/speaker-diarization-3.1)
   - [pyannote/segmentation-3.0](https://huggingface.co/pyannote/segmentation-3.0)
3. Export your token:
   ```bash
   export HF_TOKEN=your_token_here
   ```

> The first run downloads ~1GB of model weights. Subsequent runs use the cached model.

<br>

### Workflow

`shriek.py` is a two-step process:

**Step 1 — Identify speakers**

Diarize all MP3s in a directory and export a short audio sample for each unique speaker label so you can listen and identify which label belongs to your target.

```bash
python3 shriek.py --mode identify --input ./audio
```

This prints a full speaker timeline and writes samples to `./audio/_speaker_samples/SPEAKER_00_sample.mp3`, etc.

**Step 2 — Extract the target speaker**

Once you know the label (e.g. `SPEAKER_00`), extract every segment of that speaker across all files:

```bash
python3 shriek.py --mode extract --input ./audio --speaker SPEAKER_00
```

Extracted output is written to `extracted/` inside whichever directory you passed as `--input`, unless you override it with `--output`.

<br>

### Removing background music/noise

If your source audio has music or other background noise mixed in with the voice (e.g. a video clip, not a clean call recording), pass `--denoise` on either step:

```bash
python3 shriek.py --mode identify --input ./audio --denoise
```

This runs Demucs vocal separation on every MP3 in `--input` first, writing cleaned, music-free copies to `./audio/_vocals_only/`, and diarizes/extracts from that cleaned audio instead of the original. Isolating vocals first also tends to improve diarization accuracy itself, not just the final clip quality, since background music can otherwise interfere with speaker identification. Files already isolated in a previous run are skipped.

Note: since diarization/extraction runs against `_vocals_only/`, that becomes the effective `--input` for that run — e.g. an `extract` step afterward should point `--input` at `./audio/_vocals_only`, and its output will land in `./audio/_vocals_only/extracted/`.

<br>

### Options

| Flag | Description |
|------|-------------|
| `--mode` | `identify` — map speaker labels / `extract` — pull target speaker (required) |
| `--input` | Directory containing MP3 files (required) |
| `--speaker` | Speaker label to extract, e.g. `SPEAKER_00` (required for extract mode) |
| `--output` | Output directory for extracted audio (default: `<input>/extracted`) |
| `--token` | HuggingFace token — falls back to `$HF_TOKEN` env var |
| `--sample-duration` | Length in seconds of sample clips in identify mode (default: `6`) |
| `--denoise` | Strip background music/noise via Demucs before diarizing (requires `pip install demucs`) |

<br>

### Output Structure

```
extracted/
├── clips/
│   ├── interview1_SPEAKER_00_000_12.3s-18.7s.mp3
│   ├── interview1_SPEAKER_00_001_34.1s-41.8s.mp3
│   └── interview2_SPEAKER_00_000_5.0s-11.2s.mp3
├── interview1_SPEAKER_00_merged.mp3
├── interview2_SPEAKER_00_merged.mp3
└── ALL_SPEAKER_00_merged.mp3
```

- **`clips/`** — every individual segment, named `<source>_<label>_<index>_<start>s-<end>s.mp3`
- **`<source>_<label>_merged.mp3`** — all segments from a single input file concatenated
- **`ALL_<label>_merged.mp3`** — single merged file across all input files — the primary voice clone training input

<br>

---

## Legal

This tool is intended for **authorized security testing, red team engagements, and security research only**. All audio sources searched are publicly available. The user is responsible for ensuring their use complies with applicable laws, platform terms of service, and engagement scope.

<br>

---

<details>
<summary>Author</summary>
<strong>Author: <a href="https://github.com/reno777">reno777</a></strong>
</details>
