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

## Legal

This tool is intended for **authorized security testing, red team engagements, and security research only**. All audio sources searched are publicly available. The user is responsible for ensuring their use complies with applicable laws, platform terms of service, and engagement scope.

<br>

---

<details>
<summary>Author</summary>
<strong>Author: <a href="https://github.com/reno777">reno777</a></strong>
</details>
