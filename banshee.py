#!/usr/bin/env python3
# Banshee - Voice OSINT Framework for AI Vishing Engagements
# Author: reno777 (https://github.com/reno777)
# Version: 1.1.0

# ── IMPORTS ──────────────────────────────────────────────────────────────────

import os
import sys
import json
import time
import hashlib
import re
import argparse
import requests
import yt_dlp
from urllib.parse import quote_plus
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

# ── COLORS ───────────────────────────────────────────────────────────────────

Re  = '\033[1;31m'   # red
Gr  = '\033[1;32m'   # green
Ye  = '\033[1;33m'   # yellow
Ma  = '\033[1;35m'   # magenta
Cy  = '\033[1;36m'   # cyan
Wh  = '\033[1;37m'   # white
Dim = '\033[2m'       # dim
Rs  = '\033[0m'       # reset

# ── CONFIG ───────────────────────────────────────────────────────────────────
# API keys are persisted to ~/.banshee/config.json so they only need to be
# entered once. Keys are resolved at runtime and saved on first entry.

CONFIG_PATH = Path.home() / '.banshee' / 'config.json'

DEFAULT_CONFIG = {
    'youtube_api_key':      '',
    'listen_notes_key':     '',
    'podcast_index_key':    '',
    'podcast_index_secret': '',
    'hunter_api_key':       '',
}

def load_config():
    """Load config from disk, creating the file with defaults if it doesn't exist."""
    if not CONFIG_PATH.exists():
        CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        save_config(DEFAULT_CONFIG)
        return DEFAULT_CONFIG.copy()
    try:
        with open(CONFIG_PATH) as f:
            stored = json.load(f)
        config = DEFAULT_CONFIG.copy()
        config.update(stored)
        return config
    except Exception:
        return DEFAULT_CONFIG.copy()

def save_config(config):
    """Persist config to disk."""
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(CONFIG_PATH, 'w') as f:
        json.dump(config, f, indent=2)

def resolve_key(config, key_name, prompt_text, quiet=False):
    """Return a stored API key. If missing and not quiet, prompt and save it."""
    if config.get(key_name):
        return config[key_name]
    if quiet:
        return ''
    val = input(f"\n  {Wh}{prompt_text}\n  {Dim}(saved to {CONFIG_PATH} after first entry){Rs} {Wh}: {Gr}").strip()
    print(Rs, end='')
    if val:
        config[key_name] = val
        save_config(config)
    return val

# ── OUTPUT HELPERS ────────────────────────────────────────────────────────────
# All helpers accept an optional buf= list. When provided, output is appended
# to the buffer instead of printed — used for thread-safe parallel execution.

def _ln(text, buf=None):
    if buf is not None:
        buf.append(text)
    else:
        print(text)

def print_banner(quiet=False):
    """Print the Banshee ASCII banner. Skipped with --quiet."""
    if quiet:
        return
    sys.stderr.write(rf"""
{Ma}  .~.~.~.~.~.~.~.~.~.~.~.~.~.~.~.~.~.~.~.~.~.~.~.~.~.~.~.~.
{Rs}
{Ma}          )          )          )
{Ma}         ) \        ) \        ) \
{Ma}        / ) (      / ) (      / ) (
{Ma}        \(_)/      \(_)/      \(_)/
{Rs}
{Wh}   ██████╗  █████╗ ███╗  ██╗███████╗██╗  ██╗███████╗███████╗
{Wh}   ██╔══██╗██╔══██╗████╗ ██║██╔════╝██║  ██║██╔════╝██╔════╝
{Wh}   ██████╔╝███████║██╔██╗██║███████╗███████║█████╗  █████╗
{Wh}   ██╔══██╗██╔══██║██║╚██╗██║╚════██║██╔══██║██╔══╝  ██╔══╝
{Wh}   ██████╔╝██║  ██║██║ ╚████║███████║██║  ██║███████╗███████╗
{Wh}   ╚═════╝ ╚═╝  ╚═╝╚═╝  ╚═══╝╚══════╝╚═╝  ╚═╝╚══════╝╚══════╝
{Rs}
{Cy}        Voice OSINT Framework for AI Vishing Engagements
{Dim}                        by reno777
{Ma}
  .~.~.~.~.~.~.~.~.~.~.~.~.~.~.~.~.~.~.~.~.~.~.~.~.~.~.~.~.
{Rs}
""")

def section(title, buf=None):
    _ln(f"\n{Ma}  ~~~ {Wh}{title} {Ma}~~~{Rs}", buf)

def divider(buf=None):
    _ln(f"{Ma}  {'~' * 55}{Rs}", buf)

def found(label, value, log=None, buf=None):
    _ln(f"  {Wh}[ {Gr}+{Wh} ] {label:<18}: {Gr}{value}{Rs}", buf)
    if log is not None:
        log.append(f"[+] {label}: {value}")

def info(msg, buf=None):
    _ln(f"  {Cy}[*]{Rs} {msg}", buf)

def warn(msg, buf=None):
    _ln(f"  {Ye}[~]{Rs} {msg}", buf)

def err(msg, buf=None):
    _ln(f"  {Re}[!]{Rs} {msg}", buf)

# ── YOUTUBE HELPERS ───────────────────────────────────────────────────────────

def _name_matches(name, title, description):
    """
    Strict name presence check using word-boundary regex.
    Simple substring matching (e.g. 'notari' in 'notarino') produces false
    positives. This requires each name part to appear as a whole word.

    Returns True if:
      - The full name appears as a contiguous phrase anywhere (title or desc), OR
      - All name parts appear as whole words within the title alone.
    """
    name_l  = name.lower()
    title_l = title.lower()
    desc_l  = description.lower()
    parts   = name_l.split()

    # Full name as exact phrase anywhere
    phrase_pat = r'\b' + re.escape(name_l) + r'\b'
    if re.search(phrase_pat, title_l + ' ' + desc_l):
        return True

    # All parts as whole words in the title (parts in desc alone is too loose)
    if all(re.search(r'\b' + re.escape(p) + r'\b', title_l) for p in parts):
        return True

    return False


def _relevance_score(title, description, name):
    """
    Score how prominently the target's name appears in a video result.
    Higher score = name appears more prominently. Used to rank YouTube results.
    Uses word-boundary matching consistent with _name_matches.
    """
    name_l  = name.lower()
    parts   = name_l.split()
    title_l = title.lower()
    desc_l  = description.lower()

    phrase_pat = r'\b' + re.escape(name_l) + r'\b'

    if re.search(phrase_pat, title_l):
        return 10   # full name phrase in title
    if all(re.search(r'\b' + re.escape(p) + r'\b', title_l) for p in parts):
        return 7    # all parts as whole words in title
    if re.search(phrase_pat, desc_l):
        return 4    # full name phrase in description
    return 2        # parts found as whole words across title+desc (already passed _name_matches)


def _fetch_full_snippets(video_ids, api_key):
    """
    Fetch full video snippets (including un-truncated descriptions) via videos.list.
    Costs 1 quota unit vs 100 for search — cheap to call after finding candidates.
    Returns {video_id: snippet_dict}.
    """
    if not video_ids:
        return {}
    try:
        resp = requests.get(
            'https://www.googleapis.com/youtube/v3/videos',
            params={'part': 'snippet', 'id': ','.join(video_ids), 'key': api_key},
            timeout=10
        )
        if resp.status_code == 200:
            return {item['id']: item['snippet'] for item in resp.json().get('items', [])}
    except Exception:
        pass
    return {}


def _find_employer_channel(employer, api_key):
    """
    Search YouTube for the employer's official channel.
    Returns the channelId string if a match is found, otherwise None.
    """
    try:
        resp = requests.get(
            'https://www.googleapis.com/youtube/v3/search',
            params={
                'part':       'snippet',
                'q':          f'{employer} official',
                'type':       'channel',
                'maxResults': 5,
                'key':        api_key,
            },
            timeout=10
        )
        if resp.status_code != 200:
            return None
        for item in resp.json().get('items', []):
            channel_title = item['snippet'].get('title', '').lower()
            # Accept if any word from the employer name appears in the channel title
            if any(w.lower() in channel_title for w in employer.split() if len(w) > 3):
                return item['id']['channelId']
    except Exception:
        pass
    return None


def _youtube_dorks(name, employer, log, buf):
    """Fallback dork links for YouTube when no API key is configured."""
    core = f'"{name}"' + (f' "{employer}"' if employer else '')
    for label, dork in [
        ('Interview',  f'{core} (interview OR panel OR talk) site:youtube.com'),
        ('Keynote',    f'{core} (keynote OR conference OR presentation) site:youtube.com'),
        ('Podcast',    f'{core} podcast site:youtube.com'),
        ('News clip',  f'{core} (news OR statement OR announcement) site:youtube.com'),
        ('Vimeo',      f'{core} (talk OR keynote OR presentation) site:vimeo.com'),
    ]:
        url = f"https://www.google.com/search?q={quote_plus(dork)}"
        _ln(f"  {Wh}[ {Cy}>{Wh} ] {label:<12}: {Cy}{url}{Rs}", buf)
        if log is not None:
            log.append(f"[dork-yt] {label}: {url}")

# ── SEARCH: YOUTUBE DATA API v3 ───────────────────────────────────────────────

def search_youtube(name, employer, api_key):
    """
    Search YouTube for video content featuring the target.

    Improvements over basic search:
    - Runs general + conference-specific + employer-channel queries in one pass
    - Fetches full descriptions via videos.list for accurate name filtering
    - Scores results by how prominently the target's name appears
    - Deduplicates across all queries
    - Falls back to dork links if no API key or no matching results

    Returns (found_urls, log_entries, output_lines).
    """
    out  = []
    log  = []
    urls = []
    seen = set()

    section("YOUTUBE", out)

    if not api_key:
        warn("No YouTube API key — generating dork links instead", out)
        warn("Get a free key at: console.cloud.google.com → YouTube Data API v3", out)
        _youtube_dorks(name, employer, log, out)
        return urls, log, out

    # Build query list — general, conference-specific, and employer-channel
    queries = [
        (f'"{name}"',              None),
        (f'"{name}" interview',    None),
        (f'"{name}" keynote',      None),
        (f'"{name}" podcast',      None),
        (f'"{name}" talk',         None),
        (f'"{name}" "DEF CON"',    None),
        (f'"{name}" "Black Hat"',  None),
        (f'"{name}" "RSA Conference"', None),
        (f'"{name}" "TEDx"',       None),
        (f'"{name}" conference',   None),
    ]
    if employer:
        queries.append((f'"{name}" "{employer}"', None))
        # Find employer's YouTube channel and search within it
        channel_id = _find_employer_channel(employer, api_key)
        if channel_id:
            queries.append((f'"{name}"', channel_id))
            info(f"Found employer channel — searching within it", out)

    # Collect candidate video IDs across all queries
    candidates = {}  # video_id -> search snippet (may be truncated)
    quota_ok   = True

    for q, channel_id in queries:
        if not quota_ok:
            break
        params = {
            'part':              'snippet',
            'q':                 q,
            'type':              'video',
            'maxResults':        10,
            'relevanceLanguage': 'en',
            'key':               api_key,
        }
        if channel_id:
            params['channelId'] = channel_id

        try:
            resp = requests.get(
                'https://www.googleapis.com/youtube/v3/search',
                params=params,
                timeout=10
            )
            if resp.status_code == 403:
                err("YouTube API quota exceeded or key is invalid", out)
                quota_ok = False
                break
            if resp.status_code != 200:
                err(f"YouTube API error: HTTP {resp.status_code}", out)
                break
            for item in resp.json().get('items', []):
                vid_id = item['id'].get('videoId')
                if vid_id and vid_id not in candidates:
                    candidates[vid_id] = item['snippet']
        except Exception as e:
            err(f"YouTube search error: {e}", out)
            break

    if not candidates:
        warn("No YouTube candidates found — falling back to dork links", out)
        _youtube_dorks(name, employer, log, out)
        return urls, log, out

    # Fetch full descriptions for all candidates in one batch (cheap API call)
    full_snippets = _fetch_full_snippets(list(candidates.keys()), api_key)

    # Score and filter — strict word-boundary name match required
    scored = []
    for vid_id, search_snip in candidates.items():
        snip  = full_snippets.get(vid_id, search_snip)
        title = snip.get('title', '')
        desc  = snip.get('description', '')

        if not _name_matches(name, title, desc):
            continue  # name not found as whole words — skip

        score = _relevance_score(title, desc, name)
        scored.append((score, vid_id, snip))

    # Sort highest relevance first
    scored.sort(key=lambda x: x[0], reverse=True)

    for score, vid_id, snip in scored:
        if vid_id in seen:
            continue
        seen.add(vid_id)
        url = f"https://www.youtube.com/watch?v={vid_id}"
        urls.append(url)
        found("Title",     snip.get('title', 'N/A'),         log, out)
        found("Channel",   snip.get('channelTitle', 'N/A'),  log, out)
        found("Date",      snip.get('publishedAt', '')[:10], log, out)
        found("Relevance", f"{score}/10",                    None, out)
        found("URL",       url,                              log, out)
        _ln('', out)

    if not urls:
        warn("No YouTube results matched the target name — falling back to dork links", out)
        _youtube_dorks(name, employer, log, out)

    return urls, log, out

# ── SEARCH: SOUNDCLOUD ────────────────────────────────────────────────────────

def search_soundcloud(name, employer):
    """
    Generate SoundCloud search links for the target.
    SoundCloud API access requires a paid artist account, so this section
    produces direct search URLs for manual review instead.
    Returns ([], log_entries, output_lines).
    """
    out   = []
    log   = []
    query = f"{name} {employer}".strip() if employer else name

    section("SOUNDCLOUD", out)

    for label, q in [
        ('General',   query),
        ('Interview', f"{name} interview"),
        ('Podcast',   f"{name} podcast"),
        ('Talk',      f"{name} talk"),
    ]:
        url = f"https://soundcloud.com/search?q={quote_plus(q)}"
        _ln(f"  {Wh}[ {Cy}>{Wh} ] {label:<12}: {Cy}{url}{Rs}", out)
        log.append(f"[soundcloud] {label}: {url}")

    return [], log, out

# ── SEARCH: LISTEN NOTES API ──────────────────────────────────────────────────

def search_listen_notes(name, employer, api_key):
    """
    Search Listen Notes for podcast episodes featuring the target.
    Filters results to only include episodes where the name appears in the content.
    Returns (found_urls, log_entries, output_lines).
    """
    out  = []
    log  = []
    urls = []

    section("LISTEN NOTES (PODCASTS)", out)

    if not api_key:
        warn("No Listen Notes API key — skipping", out)
        warn("Get a free key at: listennotes.com/api", out)
        return urls, log, out

    query      = f"{name} {employer}".strip() if employer else name
    name_parts = [p.lower() for p in name.split() if len(p) > 1]

    try:
        resp = requests.get(
            'https://listen-api.listennotes.com/api/v2/search',
            headers={'X-ListenAPI-Key': api_key},
            params={'q': query, 'type': 'episode', 'language': 'English'},
            timeout=10
        )
        if resp.status_code == 401:
            err("Invalid Listen Notes API key", out)
            return urls, log, out
        if resp.status_code != 200:
            err(f"Listen Notes error: HTTP {resp.status_code}", out)
            return urls, log, out

        results = resp.json().get('results', [])
        if not results:
            warn(f"No Listen Notes episodes found for: {name}", out)
            return urls, log, out

        for ep in results[:8]:
            title    = ep.get('title_original', 'N/A')
            desc     = ep.get('description_original', '') or ''
            podcast  = ep.get('podcast', {}).get('title_original', 'N/A')
            haystack = (title + ' ' + desc).lower()

            if not all(p in haystack for p in name_parts):
                continue

            pub_ms = ep.get('pub_date_ms', 0)
            pub    = time.strftime('%Y-%m-%d', time.localtime(pub_ms / 1000)) if pub_ms else 'N/A'
            audio  = ep.get('audio', '')
            link   = ep.get('listennotes_url', 'N/A')

            if audio:
                urls.append(audio)

            found("Title",     title,   log, out)
            found("Podcast",   podcast, log, out)
            found("Date",      pub,     None, out)
            if audio:
                found("Audio URL", audio, log, out)
            found("Link",      link,    log, out)
            _ln('', out)

    except Exception as e:
        err(f"Listen Notes error: {e}", out)

    if not urls:
        warn(f"No Listen Notes episodes matched: {name}", out)

    return urls, log, out

# ── SEARCH: PODCAST INDEX API ─────────────────────────────────────────────────

def search_podcast_index(name, api_key, api_secret):
    """
    Search Podcast Index for podcast feeds mentioning the target.
    Parses each feed's RSS to extract direct episode audio URLs.
    Free credentials at podcastindex.org — uses HMAC-SHA1 auth.
    Returns (found_urls, log_entries, output_lines).
    """
    out  = []
    log  = []
    urls = []

    section("PODCAST INDEX", out)

    if not api_key or not api_secret:
        warn("No Podcast Index credentials — skipping", out)
        warn("Free registration at: podcastindex.org", out)
        return urls, log, out

    try:
        epoch     = str(int(time.time()))
        auth_hash = hashlib.sha1(f"{api_key}{api_secret}{epoch}".encode()).hexdigest()
        headers   = {
            'X-Auth-Date':   epoch,
            'X-Auth-Key':    api_key,
            'Authorization': auth_hash,
            'User-Agent':    'Banshee-OSINT',
        }
        resp = requests.get(
            'https://api.podcastindex.org/api/1.0/search/byterm',
            headers=headers,
            params={'q': name, 'max': 10},
            timeout=10
        )
        if resp.status_code != 200:
            err(f"Podcast Index error: HTTP {resp.status_code}", out)
            return urls, log, out

        feeds = resp.json().get('feeds', [])
        if not feeds:
            warn(f"No Podcast Index feeds found for: {name}", out)
            return urls, log, out

        first_name = name.split()[0].lower()

        for feed in feeds[:5]:
            rss_url = feed.get('url', '')
            found("Podcast", feed.get('title',  'N/A'), log, out)
            found("Author",  feed.get('author', 'N/A'), log, out)
            found("RSS",     rss_url,                   log, out)
            _ln('', out)

            if not rss_url:
                continue
            try:
                rss_resp   = requests.get(rss_url, timeout=10)
                xml        = rss_resp.text
                enclosures = re.findall(r'<enclosure[^>]+url=["\']([^"\']+)["\']', xml)
                titles     = re.findall(
                    r'<title>(?:<!\[CDATA\[)?([^\]<]+?)(?:\]\]>)?</title>', xml
                )
                if first_name not in xml.lower():
                    continue
                for i, audio_url in enumerate(enclosures[:5]):
                    title = titles[i + 1].strip() if i + 1 < len(titles) else f"Episode {i + 1}"
                    urls.append(audio_url)
                    found("Episode", title,     log, out)
                    found("Audio",   audio_url, log, out)
                    _ln('', out)
            except Exception:
                pass

    except Exception as e:
        err(f"Podcast Index error: {e}", out)

    return urls, log, out

# ── SEARCH: INTERNET ARCHIVE ──────────────────────────────────────────────────

def search_archive(name, employer):
    """
    Search the Internet Archive for audio AND video recordings featuring the target.
    Searches both mediatype:audio and mediatype:movies — conference talks are often
    stored as video even when only the audio is useful.
    No API key required.
    Returns (found_urls, log_entries, output_lines).
    """
    out  = []
    log  = []
    urls = []

    section("INTERNET ARCHIVE", out)

    query = f'"{name}"' + (f' "{employer}"' if employer else '')

    for mediatype in ('audio', 'movies'):
        try:
            resp = requests.get(
                'https://archive.org/advancedsearch.php',
                params={
                    'q':      f'{query} AND mediatype:{mediatype}',
                    'fl[]':   ['identifier', 'title', 'creator', 'date'],
                    'output': 'json',
                    'rows':   10,
                },
                timeout=10
            )
            docs = resp.json().get('response', {}).get('docs', [])
            if not docs:
                continue

            label = 'Audio' if mediatype == 'audio' else 'Video'
            info(f"{label} recordings:", out)

            for doc in docs:
                ident = doc.get('identifier', '')
                url   = f"https://archive.org/details/{ident}"
                if url in urls:
                    continue
                urls.append(url)
                found("Title",   doc.get('title',   'N/A'), log, out)
                found("Creator", doc.get('creator', 'N/A'), log, out)
                found("Type",    label,                     None, out)
                found("Date",    doc.get('date',    'N/A'), None, out)
                found("URL",     url,                       log, out)
                _ln('', out)

        except Exception as e:
            err(f"Internet Archive ({mediatype}) error: {e}", out)

    if not urls:
        warn(f"No Internet Archive recordings found for: {name}", out)

    return urls, log, out

# ── DORKS ─────────────────────────────────────────────────────────────────────

def print_dorks(name, employer):
    """
    Generate targeted Google dork links for manual audio hunting.
    Covers conferences, earnings calls, podcasts, SoundCloud, and raw audio files.
    Returns ([], log_entries, output_lines).
    """
    out  = []
    log  = []
    core = f'"{name}"' + (f' "{employer}"' if employer else '')

    section("CONFERENCE & TALK DORKS", out)
    for label, dork in [
        ('TED',       f'{core} site:ted.com'),
        ('DEF CON',   f'{core} "DEF CON" site:youtube.com'),
        ('RSA',       f'{core} "RSA Conference" site:youtube.com'),
        ('Black Hat', f'{core} "Black Hat" site:youtube.com'),
        ('BSides',    f'{core} "BSides" site:youtube.com'),
        ('Any conf',  f'{core} (conference OR summit OR keynote OR symposium) site:youtube.com'),
        ('Vimeo',     f'{core} (talk OR keynote OR presentation) site:vimeo.com'),
    ]:
        url = f"https://www.google.com/search?q={quote_plus(dork)}"
        _ln(f"  {Wh}[ {Cy}>{Wh} ] {label:<12}: {Cy}{url}{Rs}", out)
        log.append(f"[dork] {label}: {url}")

    if employer:
        section("EARNINGS CALLS & INVESTOR RELATIONS", out)
        info("Quarterly earnings calls often contain hours of clean, uncompressed executive audio", out)
        for label, dork in [
            ('Earnings',  f'"{employer}" "earnings call" "{name}"'),
            ('IR page',   f'"{employer}" "investor relations" transcript call'),
            ('CNBC',      f'{core} (CNBC OR Bloomberg OR "Fox Business")'),
            ('SEC',       f'"{employer}" "conference call" site:sec.gov'),
        ]:
            url = f"https://www.google.com/search?q={quote_plus(dork)}"
            _ln(f"  {Wh}[ {Cy}>{Wh} ] {label:<12}: {Cy}{url}{Rs}", out)
            log.append(f"[dork] {label}: {url}")

    section("PODCAST MANUAL SEARCH", out)
    pod_q = quote_plus(f"{name} {employer}".strip() if employer else name)
    for label, url in [
        ('Listen Notes', f"https://www.listennotes.com/search/?q={pod_q}"),
        ('Spotify',      f"https://open.spotify.com/search/{pod_q}/podcasts"),
        ('Apple',        f"https://www.google.com/search?q={quote_plus(core + ' site:podcasts.apple.com')}"),
        ('SoundCloud',   f"https://soundcloud.com/search?q={pod_q}"),
        ('Google',       f"https://www.google.com/search?q={quote_plus(core + ' podcast')}"),
    ]:
        _ln(f"  {Wh}[ {Cy}>{Wh} ] {label:<12}: {Cy}{url}{Rs}", out)
        log.append(f"[dork] {label}: {url}")

    section("RAW AUDIO FILE DORKS", out)
    info("Searches Google for loose audio files — useful for archived speeches and interviews", out)
    for ext in ('mp3', 'wav', 'm4a', 'ogg', 'flac'):
        url = f"https://www.google.com/search?q={quote_plus(f'{core} filetype:{ext}')}"
        _ln(f"  {Wh}[ {Cy}>{Wh} ] .{ext:<5}: {Cy}{url}{Rs}", out)
        log.append(f"[dork] .{ext}: {url}")

    return [], log, out

# ── COMPANY RECON HELPERS ─────────────────────────────────────────────────────

# Keyword tiers for scoring how valuable a role is as a vishing target.
# Checked top-down — first match wins.
_POSITION_TIERS = [
    (10, ('ceo', 'chief executive', 'president', 'coo', 'chief operating',
          'cfo', 'chief financial', 'cto', 'chief technology', 'ciso',
          'cio', 'chief information', 'cmo', 'chief marketing', 'chro')),
    (9,  ('controller', 'treasurer', 'payroll', 'vp finance', 'finance director',
          'vp it', 'it director', 'hr director', 'director of human')),
    (8,  ('accounts payable', 'accounts receivable', 'vice president',
          'human resources', 'benefits', 'sysadmin', 'systems administrator',
          'network admin', 'security manager', 'it manager')),
    (7,  ('accounting', 'financial', 'helpdesk', 'help desk', 'it support',
          'desktop support', 'director', 'security analyst')),
    (5,  ('manager', 'supervisor', 'lead', 'senior')),
    (3,  ('coordinator', 'specialist', 'analyst', 'associate')),
]

def _score_position(position):
    """Return a 0-10 vishing-value score for a job title."""
    pos = (position or '').lower()
    for score, keywords in _POSITION_TIERS:
        if any(k in pos for k in keywords):
            return score
    return 2  # unknown / generic


def _vishing_pretexts(position):
    """Return suggested vishing scenario descriptions based on the target's role."""
    pos = (position or '').lower()
    if any(k in pos for k in ('ceo', 'chief executive', 'president', 'coo')):
        return [
            'Urgent board resolution requiring verbal authorization',
            'Legal counsel requesting executive availability',
            'Investor inquiry requiring direct executive contact',
        ]
    if any(k in pos for k in ('cfo', 'chief financial', 'controller', 'treasurer')):
        return [
            'Emergency wire transfer — vendor account change',
            'External auditor requesting financial verification',
            'Tax authority callback requiring immediate response',
        ]
    if any(k in pos for k in ('cto', 'cio', 'ciso', 'it director', 'vp it', 'security manager')):
        return [
            'Cloud provider security incident requiring account verification',
            'SSL/VPN certificate expiry causing outage',
            'Privileged access review from compliance team',
        ]
    if any(k in pos for k in ('helpdesk', 'help desk', 'it support', 'desktop', 'sysadmin')):
        return [
            'Executive password reset with urgency escalation',
            'MFA device replacement for traveling executive',
            'Emergency remote access provisioning',
        ]
    if any(k in pos for k in ('hr', 'human resources', 'payroll', 'benefits')):
        return [
            'Employee direct deposit change request',
            'W2 correction from payroll provider',
            'Benefits enrollment system credential reset',
        ]
    if any(k in pos for k in ('accounts payable', 'accounts receivable', 'accounting', 'financial')):
        return [
            'Vendor bank account update — payment pending',
            'Invoice dispute requiring authorization code',
            'ACH routing change from known vendor',
        ]
    if any(k in pos for k in ('vice president', 'vp', 'svp', 'evp', 'director')):
        return [
            'Contract approval escalation from legal',
            'Compliance verification call from regulator',
            'Budget authorization needed before deadline',
        ]
    return [
        'IT security audit — credential verification',
        'Delivery confirmation for sensitive shipment',
        'Policy acknowledgment required by HR',
    ]


def _quick_audio_scan(name, company, yt_key):
    """
    Lightweight per-employee audio scan used during company recon.
    Runs one YouTube search + one Archive search rather than the full deep dive.
    Keeps quota usage low (~101 units per employee) when scanning many people.
    Returns (url_count, found_urls, log_entries).
    """
    urls = []
    log  = []

    # Single YouTube search — one query, filtered by name presence
    if yt_key:
        try:
            resp = requests.get(
                'https://www.googleapis.com/youtube/v3/search',
                params={
                    'part':              'snippet',
                    'q':                 f'"{name}"',
                    'type':              'video',
                    'maxResults':        5,
                    'relevanceLanguage': 'en',
                    'key':               yt_key,
                },
                timeout=10
            )
            if resp.status_code == 200:
                items      = resp.json().get('items', [])
                vid_ids    = [i['id'].get('videoId') for i in items if i['id'].get('videoId')]
                vid_snips  = {i['id']['videoId']: i['snippet'] for i in items if i['id'].get('videoId')}
                full_snips = _fetch_full_snippets(vid_ids, yt_key)
                for vid_id in vid_ids:
                    snip  = full_snips.get(vid_id, vid_snips[vid_id])
                    title = snip.get('title', '')
                    desc  = snip.get('description', '')
                    if _name_matches(name, title, desc):
                        url = f"https://www.youtube.com/watch?v={vid_id}"
                        urls.append(url)
                        log.append(f"[yt] {title}: {url}")
        except Exception:
            pass

    # Internet Archive — free, no quota
    try:
        for mediatype in ('audio', 'movies'):
            resp = requests.get(
                'https://archive.org/advancedsearch.php',
                params={
                    'q':      f'"{name}" AND mediatype:{mediatype}',
                    'fl[]':   ['identifier', 'title'],
                    'output': 'json',
                    'rows':   3,
                },
                timeout=10
            )
            for doc in resp.json().get('response', {}).get('docs', []):
                url = f"https://archive.org/details/{doc.get('identifier', '')}"
                if url not in urls:
                    urls.append(url)
                    log.append(f"[archive] {doc.get('title', 'N/A')}: {url}")
    except Exception:
        pass

    return len(urls), urls, log


def _linkedin_employee_dorks(company, log):
    """
    Fallback when Hunter.io finds no results — generate Google dorks
    to manually enumerate company employees on LinkedIn.
    """
    section("LINKEDIN EMPLOYEE DORKS")
    info("Use these to manually enumerate employees, then run with -t for individual deep dives")
    for label, dork in [
        ('All employees', f'site:linkedin.com/in "{company}"'),
        ('Executives',    f'site:linkedin.com/in "{company}" (CEO OR CFO OR CTO OR CISO OR COO)'),
        ('Finance',       f'site:linkedin.com/in "{company}" (CFO OR controller OR treasurer OR "finance director")'),
        ('IT/Security',   f'site:linkedin.com/in "{company}" (CTO OR CISO OR "IT director" OR sysadmin)'),
        ('HR/Payroll',    f'site:linkedin.com/in "{company}" (HR OR payroll OR "human resources")'),
    ]:
        url = f"https://www.google.com/search?q={quote_plus(dork)}"
        print(f"  {Wh}[ {Cy}>{Wh} ] {label:<20}: {Cy}{url}{Rs}")
        log.append(f"[linkedin] {label}: {url}")

# ── COMPANY HUNT ──────────────────────────────────────────────────────────────

def company_hunt(company, config, log, yt_key='', quiet=False):
    """
    Company recon and target prioritization engine.

    Phase 1 — Employee discovery via Hunter.io domain search.
    Phase 2 — Score each employee's role by vishing value (0-10).
    Phase 3 — Quick parallel audio scan per employee (YouTube + Archive).
    Phase 4 — Composite score: position (65%) + audio presence (35%).
    Phase 5 — Print top 5 ranked targets with suggested vishing pretexts.

    Falls back to LinkedIn dork links if Hunter.io returns no results.
    Returns a list of audio URLs from the top 5 targets.
    """
    section(f"COMPANY RECON: {company}")

    hunter_key = resolve_key(
        config, 'hunter_api_key',
        'Hunter.io API key (hunter.io/api-keys — enter to skip)',
        quiet=quiet
    )

    # ── Phase 1: Employee discovery ──────────────────────────────────────────
    employees = []

    if hunter_key:
        info(f"Searching Hunter.io for {company} employees...")
        try:
            resp = requests.get(
                'https://api.hunter.io/v2/domain-search',
                params={'company': company, 'api_key': hunter_key, 'limit': 100},
                timeout=15
            )
            if resp.status_code == 401:
                err("Invalid Hunter.io API key")
            elif resp.status_code == 200:
                data   = resp.json().get('data', {})
                domain = data.get('domain', 'unknown')
                emails = data.get('emails', [])
                info(f"Domain: {domain}  —  {len(emails)} contacts found")
                for e in emails:
                    first = (e.get('first_name') or '').strip()
                    last  = (e.get('last_name')  or '').strip()
                    name  = f"{first} {last}".strip()
                    if name:
                        employees.append({
                            'name':     name,
                            'position': (e.get('position') or '').strip(),
                            'email':    (e.get('value')    or '').strip(),
                        })
            else:
                err(f"Hunter.io error: HTTP {resp.status_code}")
        except Exception as e:
            err(f"Hunter.io error: {e}")

    if not employees:
        warn("No employees found via Hunter.io — falling back to LinkedIn dorks")
        _linkedin_employee_dorks(company, log)
        return []

    # ── Phase 2: Score positions ─────────────────────────────────────────────
    for emp in employees:
        emp['pos_score'] = _score_position(emp['position'])

    # ── Phase 3: Quick parallel audio scan ───────────────────────────────────
    info(f"Scanning {len(employees)} employees for audio/video presence (parallel)...")

    def _scan(emp):
        return _quick_audio_scan(emp['name'], company, yt_key)

    with ThreadPoolExecutor(max_workers=10) as pool:
        futures = {pool.submit(_scan, emp): emp for emp in employees}
        for future, emp in futures.items():
            try:
                count, urls, emp_log = future.result()
            except Exception:
                count, urls, emp_log = 0, [], []
            emp['audio_count'] = count
            emp['audio_urls']  = urls
            emp['audio_log']   = emp_log

    # ── Phase 4: Composite score and sort ────────────────────────────────────
    for emp in employees:
        audio_pts      = min(emp['audio_count'], 5)         # cap raw count at 5
        emp['score']   = round(emp['pos_score'] * 0.65 + audio_pts * 0.7, 1)

    employees.sort(key=lambda x: x['score'], reverse=True)

    # ── Employee roster ───────────────────────────────────────────────────────
    section("EMPLOYEES FOUND")
    for emp in employees:
        pos_disp   = emp['position'] or 'Unknown'
        audio_disp = f"{emp['audio_count']} result(s)" if emp['audio_count'] else 'none found'
        print(f"  {Wh}{emp['name']:<28}{Dim}{pos_disp:<32}{Cy}audio: {audio_disp}{Rs}")

    # ── Phase 5: Top 5 with pretexts ─────────────────────────────────────────
    top5 = employees[:5]
    section("TOP VISHING TARGETS")

    found_urls = []
    for i, emp in enumerate(top5, 1):
        pretexts = _vishing_pretexts(emp['position'])
        pos_disp = emp['position'] or 'Unknown'

        print(f"\n  {Ma}[ #{i} ] {Wh}{emp['name']}{Rs}")
        print(f"         {Dim}Position : {pos_disp}{Rs}")
        print(f"         {Dim}Email    : {emp['email'] or 'N/A'}{Rs}")
        print(f"         {Cy}Score    : {emp['score']}/10  "
              f"(role: {emp['pos_score']}/10  |  audio: {emp['audio_count']} result(s)){Rs}")

        if emp['audio_urls']:
            print(f"         {Gr}Audio/Video:{Rs}")
            for url in emp['audio_urls'][:3]:
                print(f"           {Gr}{url}{Rs}")
            found_urls.extend(emp['audio_urls'])

        print(f"         {Ye}Suggested pretexts:{Rs}")
        for p in pretexts:
            print(f"           {Ye}•{Rs} {p}")

        log.append(f"\n[target-{i}] {emp['name']} | {pos_disp} | score:{emp['score']}")
        for url in emp['audio_urls']:
            log.append(f"  [audio] {url}")
        for emp_log_line in emp['audio_log']:
            log.append(f"  {emp_log_line}")
        for p in pretexts:
            log.append(f"  [pretext] {p}")

    return found_urls

# ── DOWNLOAD ──────────────────────────────────────────────────────────────────

def download_audio(urls, output_dir, quiet=False):
    """
    Download audio from a list of URLs using yt-dlp.
    Supports YouTube, Vimeo, SoundCloud, direct MP3s, and 1000+ other sites.
    Attempts MP3 extraction via ffmpeg; falls back to native format if not installed.
    """
    if not urls:
        warn("No downloadable URLs to process")
        return

    os.makedirs(output_dir, exist_ok=True)
    info(f"Downloading {len(urls)} file(s) to: {output_dir}/")

    ydl_opts = {
        'format':         'bestaudio/best',
        'outtmpl':        os.path.join(output_dir, '%(title)s.%(ext)s'),
        'quiet':          quiet,
        'no_warnings':    True,
        'postprocessors': [{'key': 'FFmpegExtractAudio', 'preferredcodec': 'mp3'}],
    }

    for i, url in enumerate(urls, 1):
        print(f"\n  {Cy}[{i}/{len(urls)}]{Rs} {url}")
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                ydl.download([url])
        except Exception:
            try:
                fallback = {k: v for k, v in ydl_opts.items() if k != 'postprocessors'}
                with yt_dlp.YoutubeDL(fallback) as ydl:
                    ydl.download([url])
            except Exception as e:
                err(f"Download failed: {e}")

    info(f"Download complete — files saved to: {output_dir}/")

# ── EXPORT ────────────────────────────────────────────────────────────────────

def export_results(log, label, output_dir):
    """Save all found results and dork links to a timestamped text file."""
    if not log:
        return
    safe  = label.replace(' ', '_')
    ts    = time.strftime('%Y%m%d_%H%M%S')
    fname = os.path.join(output_dir, f"{safe}_banshee_{ts}.txt")
    try:
        os.makedirs(output_dir, exist_ok=True)
        with open(fname, 'w') as f:
            f.write(f"Banshee Results — {label}\n")
            f.write(f"Generated : {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
            f.write('~' * 60 + '\n\n')
            for line in log:
                f.write(line + '\n')
        info(f"Results saved to: {fname}")
    except Exception as e:
        err(f"Could not save results file: {e}")

# ── CLI ───────────────────────────────────────────────────────────────────────

def build_parser():
    parser = argparse.ArgumentParser(
        prog='banshee',
        description=(
            f"\n  {Ma}~ Banshee — Voice OSINT for AI Vishing Engagements ~{Rs}\n"
            f"  {Dim}API keys are stored in ~/.banshee/config.json after first entry{Rs}"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "examples:\n"
            '  banshee.py -t "John Smith" -e "Acme Corp" --all\n'
            '  banshee.py -t "John Smith" --youtube --podcasts -d\n'
            '  banshee.py -c "Acme Corp"\n'
            '  banshee.py -t "John Smith" --dorks\n'
            '  banshee.py -t "John Smith" -a -d -o ./results -q\n'
        )
    )

    tgt = parser.add_argument_group('target')
    tgt.add_argument('-t', '--target',   metavar='NAME',    help='Target full name')
    tgt.add_argument('-e', '--employer', metavar='COMPANY', help='Target employer / company')
    tgt.add_argument('-c', '--company',  metavar='COMPANY', help='Company-wide hunt (no specific person)')

    src = parser.add_argument_group('sources  (default: all when --target is given)')
    src.add_argument('--youtube',    action='store_true', help='Search YouTube (YouTube Data API v3)')
    src.add_argument('--soundcloud', action='store_true', help='Search SoundCloud')
    src.add_argument('--podcasts',   action='store_true', help='Search Listen Notes + Podcast Index')
    src.add_argument('--archive',    action='store_true', help='Search Internet Archive (audio + video)')
    src.add_argument('--dorks',      action='store_true', help='Print Google dork links')
    src.add_argument('--all', '-a',  action='store_true', help='Run all sources')

    out = parser.add_argument_group('output')
    out.add_argument('-d', '--download', action='store_true', help='Auto-download found audio via yt-dlp')
    out.add_argument('-o', '--output',   metavar='DIR', default='.', help='Output directory (default: .)')
    out.add_argument('-q', '--quiet',    action='store_true', help='Suppress banner and status messages')

    return parser

# ── MAIN ──────────────────────────────────────────────────────────────────────

def main():
    parser = build_parser()
    args   = parser.parse_args()

    if not args.target and not args.company:
        print_banner()
        parser.print_help()
        sys.exit(0)

    print_banner(quiet=args.quiet)
    config = load_config()

    run_all = args.all or not any([
        args.youtube, args.soundcloud, args.podcasts, args.archive, args.dorks
    ])

    log        = []
    found_urls = []
    yt_key     = ''

    if args.target:
        name     = args.target.strip()
        employer = (args.employer or '').strip()

        divider()
        info(f"Target  : {name}")
        if employer:
            info(f"Employer: {employer}")
        info("Searching all sources in parallel...")
        divider()

        # ── Resolve all API keys upfront (must be sequential — interactive) ──
        ln_key = pi_key = pi_secret = ''

        if run_all or args.youtube:
            yt_key = resolve_key(
                config, 'youtube_api_key',
                'YouTube Data API key (console.cloud.google.com — enter to skip)',
                quiet=args.quiet
            )
        if run_all or args.podcasts:
            ln_key = resolve_key(
                config, 'listen_notes_key',
                'Listen Notes API key (listennotes.com/api — enter to skip)',
                quiet=args.quiet
            )
            pi_key = resolve_key(
                config, 'podcast_index_key',
                'Podcast Index API key (podcastindex.org — enter to skip)',
                quiet=args.quiet
            )
            if pi_key:
                pi_secret = resolve_key(
                    config, 'podcast_index_secret',
                    'Podcast Index API secret',
                    quiet=args.quiet
                )

        # ── Run all searches in parallel ──────────────────────────────────────
        future_map = {}
        with ThreadPoolExecutor(max_workers=6) as pool:
            if run_all or args.youtube:
                future_map['youtube']       = pool.submit(search_youtube,      name, employer, yt_key)
            if run_all or args.soundcloud:
                future_map['soundcloud']    = pool.submit(search_soundcloud,   name, employer)
            if run_all or args.podcasts:
                future_map['listen_notes']  = pool.submit(search_listen_notes, name, employer, ln_key)
                future_map['podcast_index'] = pool.submit(search_podcast_index, name, pi_key, pi_secret)
            if run_all or args.archive:
                future_map['archive']       = pool.submit(search_archive,      name, employer)
            if run_all or args.dorks:
                future_map['dorks']         = pool.submit(print_dorks,         name, employer)

            results = {}
            for key, future in future_map.items():
                try:
                    results[key] = future.result()
                except Exception as e:
                    err(f"{key} failed: {e}")

        # ── Print in defined order, dedup URLs across all sources ─────────────
        global_seen = set()
        for key in ('youtube', 'soundcloud', 'listen_notes', 'podcast_index', 'archive', 'dorks'):
            if key not in results:
                continue
            src_urls, src_log, src_out = results[key]
            for line in src_out:
                print(line)
            log.extend(src_log)
            for url in src_urls:
                if url not in global_seen:
                    global_seen.add(url)
                    found_urls.append(url)

    if args.company:
        # Resolve YouTube key for per-employee quick scans if not already done
        if not args.target:
            yt_key = resolve_key(
                config, 'youtube_api_key',
                'YouTube Data API key (console.cloud.google.com — enter to skip)',
                quiet=args.quiet
            )
        found_urls += company_hunt(
            args.company.strip(), config, log, yt_key=yt_key, quiet=args.quiet
        )

    divider()
    info(f"Found {len(found_urls)} downloadable URL(s)")
    for url in found_urls:
        print(f"  {Gr}{url}{Rs}")
    divider()

    if args.download and found_urls:
        label      = (args.target or args.company).replace(' ', '_')
        ts         = time.strftime('%Y%m%d_%H%M%S')
        output_dir = os.path.join(args.output, f"{label}_audio_{ts}")
        download_audio(found_urls, output_dir, quiet=args.quiet)

    label = args.target or args.company
    export_results(log, label, args.output)


if __name__ == '__main__':
    main()
