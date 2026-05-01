#!/usr/bin/env python3
# Banshee - Voice OSINT Framework for AI Vishing Engagements
# Author: reno777 (https://github.com/reno777)
# Version: 1.0.0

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
    if val:
        config[key_name] = val
        save_config(config)
    return val

# ── OUTPUT HELPERS ────────────────────────────────────────────────────────────

def print_banner(quiet=False):
    """Print the Banshee ASCII banner to stderr. Skipped with --quiet."""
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

def section(title):
    print(f"\n{Ma}  ~~~ {Wh}{title} {Ma}~~~{Rs}")

def divider():
    print(f"{Ma}  {'~' * 55}{Rs}")

def found(label, value, log=None):
    print(f"  {Wh}[ {Gr}+{Wh} ] {label:<18}: {Gr}{value}{Rs}")
    if log is not None:
        log.append(f"[+] {label}: {value}")

def info(msg):
    print(f"  {Cy}[*]{Rs} {msg}")

def warn(msg):
    print(f"  {Ye}[~]{Rs} {msg}")

def err(msg):
    print(f"  {Re}[!]{Rs} {msg}")

# ── SEARCH: YOUTUBE DATA API v3 ───────────────────────────────────────────────

def search_youtube(name, employer, api_key, log):
    """
    Search YouTube for video content featuring the target using the Data API v3.
    Runs multiple query variations to maximize coverage across interviews,
    keynotes, podcasts, and general appearances.
    Results are filtered to only include videos where the target's name actually
    appears in the title or description — the API does not honor quoted exact-match.
    Returns a list of YouTube video URLs.
    """
    section("YOUTUBE")

    if not api_key:
        warn("No YouTube API key set — generating dork links instead")
        warn("Get a free key at: console.cloud.google.com → YouTube Data API v3")
        _youtube_dorks(name, employer, log)
        return []

    found_urls = []
    seen       = set()

    # All name parts must appear in the result for it to count as a match
    name_parts = [p.lower() for p in name.split() if len(p) > 1]

    # Multiple targeted queries — cast wide net, then filter down
    queries = [
        f'"{name}"',
        f'"{name}" interview',
        f'"{name}" keynote',
        f'"{name}" podcast',
        f'"{name}" talk',
    ]
    if employer:
        queries.append(f'"{name}" "{employer}"')

    for q in queries:
        try:
            resp = requests.get(
                'https://www.googleapis.com/youtube/v3/search',
                params={
                    'part':            'snippet',
                    'q':               q,
                    'type':            'video',
                    'maxResults':      10,         # fetch more candidates to survive filtering
                    'relevanceLanguage': 'en',     # prefer English results
                    'key':             api_key
                },
                timeout=10
            )
            if resp.status_code == 403:
                err("YouTube API quota exceeded or key is invalid")
                break
            if resp.status_code != 200:
                err(f"YouTube API error: HTTP {resp.status_code}")
                break

            for item in resp.json().get('items', []):
                vid_id = item['id'].get('videoId')
                if not vid_id or vid_id in seen:
                    continue

                snip        = item['snippet']
                title       = snip.get('title', '')
                description = snip.get('description', '')
                haystack    = (title + ' ' + description).lower()

                # Skip result if any part of the target's name is absent
                if not all(part in haystack for part in name_parts):
                    continue

                seen.add(vid_id)
                url = f"https://www.youtube.com/watch?v={vid_id}"
                found_urls.append(url)
                found("Title",   title,                            log)
                found("Channel", snip.get('channelTitle', 'N/A'), log)
                found("Date",    snip.get('publishedAt', '')[:10], log)
                found("URL",     url,                              log)
                print()

        except Exception as e:
            err(f"YouTube search error: {e}")
            break

    if not found_urls:
        warn("No YouTube results matched the target name — falling back to dork links")
        _youtube_dorks(name, employer, log)

    return found_urls


def _youtube_dorks(name, employer, log):
    """Fallback dork links for YouTube when no API key is configured."""
    core = f'"{name}"' + (f' "{employer}"' if employer else '')
    dorks = [
        ('Interview',  f'{core} (interview OR panel OR talk) site:youtube.com'),
        ('Keynote',    f'{core} (keynote OR conference OR presentation) site:youtube.com'),
        ('Podcast',    f'{core} podcast site:youtube.com'),
        ('News clip',  f'{core} (news OR statement OR announcement) site:youtube.com'),
        ('Vimeo',      f'{core} site:vimeo.com'),
    ]
    for label, dork in dorks:
        url = f"https://www.google.com/search?q={quote_plus(dork)}"
        print(f"  {Wh}[ {Cy}>{Wh} ] {label:<12}: {Cy}{url}{Rs}")
        if log is not None:
            log.append(f"[dork] {label}: {url}")

# ── SEARCH: LISTEN NOTES API ──────────────────────────────────────────────────

def search_listen_notes(name, employer, api_key, log):
    """
    Search Listen Notes for podcast episodes featuring the target.
    Returns a list of direct audio file URLs where available.
    Free API key at listennotes.com/api
    """
    section("LISTEN NOTES (PODCASTS)")

    if not api_key:
        warn("No Listen Notes API key set — skipping")
        warn("Get a free key at: listennotes.com/api")
        return []

    query = f"{name} {employer}".strip() if employer else name
    found_urls = []

    try:
        resp = requests.get(
            'https://listen-api.listennotes.com/api/v2/search',
            headers={'X-ListenAPI-Key': api_key},
            params={'q': query, 'type': 'episode', 'language': 'English'},
            timeout=10
        )
        if resp.status_code == 401:
            err("Invalid Listen Notes API key")
            return []
        if resp.status_code != 200:
            err(f"Listen Notes error: HTTP {resp.status_code}")
            return []

        results = resp.json().get('results', [])
        if not results:
            warn(f"No Listen Notes episodes found for: {name}")
            return []

        for ep in results[:8]:
            pub_ms  = ep.get('pub_date_ms', 0)
            pub     = time.strftime('%Y-%m-%d', time.localtime(pub_ms / 1000)) if pub_ms else 'N/A'
            audio   = ep.get('audio', '')
            title   = ep.get('title_original', 'N/A')
            podcast = ep.get('podcast', {}).get('title_original', 'N/A')
            link    = ep.get('listennotes_url', 'N/A')

            if audio:
                found_urls.append(audio)

            found("Title",   title,   log)
            found("Podcast", podcast, log)
            found("Date",    pub,     log)
            if audio:
                found("Audio URL", audio, log)
            found("Link", link, log)
            print()

    except Exception as e:
        err(f"Listen Notes error: {e}")

    return found_urls

# ── SEARCH: PODCAST INDEX API ─────────────────────────────────────────────────

def search_podcast_index(name, api_key, api_secret, log):
    """
    Search Podcast Index for podcast feeds mentioning the target.
    Parses each feed's RSS to extract direct episode audio URLs.
    Free credentials at podcastindex.org — uses HMAC-SHA1 auth.
    Returns a list of direct audio URLs.
    """
    section("PODCAST INDEX")

    if not api_key or not api_secret:
        warn("No Podcast Index credentials set — skipping")
        warn("Free registration at: podcastindex.org")
        return []

    found_urls = []

    try:
        # Podcast Index auth requires a SHA1 hash of key + secret + timestamp
        epoch     = str(int(time.time()))
        auth_hash = hashlib.sha1(f"{api_key}{api_secret}{epoch}".encode()).hexdigest()
        headers   = {
            'X-Auth-Date':  epoch,
            'X-Auth-Key':   api_key,
            'Authorization': auth_hash,
            'User-Agent':   'Banshee-OSINT'
        }
        resp = requests.get(
            'https://api.podcastindex.org/api/1.0/search/byterm',
            headers=headers,
            params={'q': name, 'max': 10},
            timeout=10
        )
        if resp.status_code != 200:
            err(f"Podcast Index error: HTTP {resp.status_code}")
            return []

        feeds = resp.json().get('feeds', [])
        if not feeds:
            warn(f"No Podcast Index feeds found for: {name}")
            return []

        for feed in feeds[:5]:
            rss_url = feed.get('url', '')
            found("Podcast", feed.get('title',  'N/A'), log)
            found("Author",  feed.get('author', 'N/A'), log)
            found("RSS",     rss_url,                   log)
            print()

            # Parse the RSS feed for individual episode audio enclosures
            if not rss_url:
                continue
            try:
                rss_resp  = requests.get(rss_url, timeout=10)
                xml       = rss_resp.text
                # Match audio enclosure URLs and episode titles from raw XML
                enclosures = re.findall(r'<enclosure[^>]+url=["\']([^"\']+)["\']', xml)
                titles     = re.findall(
                    r'<title>(?:<!\[CDATA\[)?([^\]<]+?)(?:\]\]>)?</title>', xml
                )
                first_name = name.split()[0].lower()
                if first_name not in xml.lower():
                    continue
                for i, audio_url in enumerate(enclosures[:5]):
                    title = titles[i + 1].strip() if i + 1 < len(titles) else f"Episode {i+1}"
                    found_urls.append(audio_url)
                    found("Episode", title,     log)
                    found("Audio",   audio_url, log)
                    print()
            except Exception:
                pass

    except Exception as e:
        err(f"Podcast Index error: {e}")

    return found_urls

# ── SEARCH: INTERNET ARCHIVE ──────────────────────────────────────────────────

def search_archive(name, employer, log):
    """
    Search the Internet Archive for audio recordings featuring the target.
    No API key required. Great for archived speeches, debates, and public
    appearances that have been removed from other platforms.
    Returns a list of Internet Archive detail page URLs.
    """
    section("INTERNET ARCHIVE")

    query = f'"{name}"' + (f' "{employer}"' if employer else '')
    found_urls = []

    try:
        resp = requests.get(
            'https://archive.org/advancedsearch.php',
            params={
                'q':      f'{query} AND mediatype:audio',
                'fl[]':   ['identifier', 'title', 'creator', 'date'],
                'output': 'json',
                'rows':   10,
            },
            timeout=10
        )
        docs = resp.json().get('response', {}).get('docs', [])
        if not docs:
            warn(f"No Internet Archive recordings found for: {name}")
            return []

        for doc in docs:
            ident = doc.get('identifier', '')
            url   = f"https://archive.org/details/{ident}"
            found_urls.append(url)
            found("Title",   doc.get('title',   'N/A'), log)
            found("Creator", doc.get('creator', 'N/A'), log)
            found("Date",    doc.get('date',    'N/A'), log)
            found("URL",     url,                       log)
            print()

    except Exception as e:
        err(f"Internet Archive error: {e}")

    return found_urls

# ── DORKS: MANUAL INVESTIGATION LINKS ────────────────────────────────────────

def print_dorks(name, employer, log):
    """
    Generate targeted Google dork links for manual audio hunting.
    Covers conferences, earnings calls, podcasts, raw audio files,
    and news media appearances.
    """
    core = f'"{name}"' + (f' "{employer}"' if employer else '')

    section("CONFERENCE & TALK DORKS")
    for label, dork in [
        ('TED',       f'{core} site:ted.com'),
        ('DEF CON',   f'{core} "DEF CON" site:youtube.com'),
        ('RSA',       f'{core} "RSA Conference" site:youtube.com'),
        ('Black Hat', f'{core} "Black Hat" site:youtube.com'),
        ('Any conf',  f'{core} (conference OR summit OR keynote OR symposium) site:youtube.com'),
        ('Vimeo',     f'{core} (talk OR keynote OR presentation) site:vimeo.com'),
    ]:
        url = f"https://www.google.com/search?q={quote_plus(dork)}"
        print(f"  {Wh}[ {Cy}>{Wh} ] {label:<12}: {Cy}{url}{Rs}")
        if log is not None:
            log.append(f"[dork] {label}: {url}")

    if employer:
        section("EARNINGS CALLS & INVESTOR RELATIONS")
        info("Quarterly earnings calls often contain hours of clean, uncompressed executive audio")
        for label, dork in [
            ('Earnings',  f'"{employer}" "earnings call" "{name}"'),
            ('IR page',   f'"{employer}" "investor relations" transcript call'),
            ('CNBC',      f'{core} (CNBC OR Bloomberg OR "Fox Business")'),
            ('SEC',       f'"{employer}" "conference call" site:sec.gov'),
        ]:
            url = f"https://www.google.com/search?q={quote_plus(dork)}"
            print(f"  {Wh}[ {Cy}>{Wh} ] {label:<12}: {Cy}{url}{Rs}")
            if log is not None:
                log.append(f"[dork] {label}: {url}")

    section("PODCAST MANUAL SEARCH")
    pod_q = quote_plus(f"{name} {employer}".strip() if employer else name)
    for label, url in [
        ('Listen Notes', f"https://www.listennotes.com/search/?q={pod_q}"),
        ('Spotify',      f"https://open.spotify.com/search/{pod_q}/podcasts"),
        ('Apple',        f"https://www.google.com/search?q={quote_plus(core + ' site:podcasts.apple.com')}"),
        ('Google',       f"https://www.google.com/search?q={quote_plus(core + ' podcast')}"),
    ]:
        print(f"  {Wh}[ {Cy}>{Wh} ] {label:<12}: {Cy}{url}{Rs}")
        if log is not None:
            log.append(f"[dork] {label}: {url}")

    section("RAW AUDIO FILE DORKS")
    info("Searches Google for loose audio files — useful for archived speeches and interviews")
    for ext in ('mp3', 'wav', 'm4a', 'ogg', 'flac'):
        url = f"https://www.google.com/search?q={quote_plus(f'{core} filetype:{ext}')}"
        print(f"  {Wh}[ {Cy}>{Wh} ] .{ext:<5}: {Cy}{url}{Rs}")
        if log is not None:
            log.append(f"[dork] .{ext}: {url}")

# ── COMPANY HUNT ──────────────────────────────────────────────────────────────

def company_hunt(company, config, log, quiet=False):
    """
    Company-wide audio sweep. Targets the organization rather than a specific
    person — useful for open-ended engagements where you need to map executive
    voices across an org. Searches YouTube, earnings calls, press conferences,
    and the Internet Archive.
    Returns a list of downloadable URLs.
    """
    section(f"COMPANY HUNT: {company}")
    core = f'"{company}"'
    found_urls = []

    # YouTube company presence
    section("YOUTUBE")
    yt_q = quote_plus(company)
    for label, url in [
        ('Official channel', f"https://www.youtube.com/results?search_query={yt_q}+official"),
        ('Earnings calls',   f"https://www.youtube.com/results?search_query={quote_plus(company + ' earnings call')}"),
        ('Exec interviews',  f"https://www.youtube.com/results?search_query={quote_plus(company + ' executive interview')}"),
        ('Press conf',       f"https://www.youtube.com/results?search_query={quote_plus(company + ' press conference')}"),
    ]:
        print(f"  {Wh}[ {Cy}>{Wh} ] {label:<20}: {Cy}{url}{Rs}")
        log.append(f"[company-yt] {label}: {url}")

    # Earnings calls and media dorks
    section("EARNINGS CALLS & MEDIA DORKS")
    info("Tip: quarterly earnings calls often have hours of clean executive audio")
    for label, dork in [
        ('Earnings call',    f'{core} "earnings call"'),
        ('Press conference', f'{core} "press conference"'),
        ('Exec interview',   f'{core} (CEO OR CTO OR CFO OR CISO) interview'),
        ('CNBC/Bloomberg',   f'{core} (CNBC OR Bloomberg OR "Fox Business")'),
        ('Podcast feature',  f'{core} podcast (CEO OR CTO OR CFO OR executive)'),
        ('Archive audio',    f'{core} site:archive.org'),
    ]:
        url = f"https://www.google.com/search?q={quote_plus(dork)}"
        print(f"  {Wh}[ {Cy}>{Wh} ] {label:<20}: {Cy}{url}{Rs}")
        log.append(f"[dork] {label}: {url}")

    # Internet Archive automated search for the company
    found_urls += search_archive(company, '', log)

    return found_urls

# ── DOWNLOAD: YT-DLP ──────────────────────────────────────────────────────────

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
        'format':        'bestaudio/best',
        'outtmpl':       os.path.join(output_dir, '%(title)s.%(ext)s'),
        'quiet':         quiet,
        'no_warnings':   True,
        # Extract audio as MP3 — requires ffmpeg; falls back gracefully if missing
        'postprocessors': [{'key': 'FFmpegExtractAudio', 'preferredcodec': 'mp3'}],
    }

    for i, url in enumerate(urls, 1):
        print(f"\n  {Cy}[{i}/{len(urls)}]{Rs} {url}")
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                ydl.download([url])
        except Exception:
            # Retry without the ffmpeg postprocessor if it isn't installed
            try:
                fallback = {k: v for k, v in ydl_opts.items() if k != 'postprocessors'}
                with yt_dlp.YoutubeDL(fallback) as ydl:
                    ydl.download([url])
            except Exception as e:
                err(f"Download failed: {e}")

    info(f"Download complete — files saved to: {output_dir}/")

# ── EXPORT RESULTS ────────────────────────────────────────────────────────────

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

# ── CLI ARGUMENT PARSER ───────────────────────────────────────────────────────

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
            '  banshee.py -t "John Smith" --youtube --podcasts --download\n'
            '  banshee.py -c "Acme Corp" --all\n'
            '  banshee.py -t "John Smith" --dorks\n'
            '  banshee.py -t "John Smith" --all -d -o ./results -q\n'
        )
    )

    tgt = parser.add_argument_group('target')
    tgt.add_argument('-t', '--target',   metavar='NAME',    help='Target full name')
    tgt.add_argument('-e', '--employer', metavar='COMPANY', help='Target employer / company')
    tgt.add_argument('-c', '--company',  metavar='COMPANY', help='Company-wide hunt (no specific person)')

    src = parser.add_argument_group('sources  (default: all sources when --target is given)')
    src.add_argument('--youtube',   action='store_true', help='Search YouTube (YouTube Data API v3)')
    src.add_argument('--podcasts',  action='store_true', help='Search Listen Notes + Podcast Index')
    src.add_argument('--archive',   action='store_true', help='Search Internet Archive (no key needed)')
    src.add_argument('--dorks',     action='store_true', help='Print Google dork links')
    src.add_argument('--all', '-a', action='store_true', help='Run all sources')

    out = parser.add_argument_group('output')
    out.add_argument('-d', '--download', action='store_true', help='Auto-download found audio via yt-dlp')
    out.add_argument('-o', '--output',   metavar='DIR', default='.', help='Output directory (default: current dir)')
    out.add_argument('-q', '--quiet',    action='store_true', help='Suppress banner and status messages')

    return parser

# ── MAIN ──────────────────────────────────────────────────────────────────────

def main():
    parser = build_parser()
    args   = parser.parse_args()

    # Show help if called with no arguments
    if not args.target and not args.company:
        print_banner()
        parser.print_help()
        sys.exit(0)

    print_banner(quiet=args.quiet)
    config = load_config()

    # Default to all sources when --target is set and no specific source is chosen
    run_all = args.all or not any([args.youtube, args.podcasts, args.archive, args.dorks])

    log        = []   # all found items accumulated for export
    found_urls = []   # downloadable URLs collected across all sources

    # ── INDIVIDUAL TARGET HUNT ────────────────────────────────────────────────
    if args.target:
        name     = args.target.strip()
        employer = (args.employer or '').strip()

        divider()
        info(f"Target  : {name}")
        if employer:
            info(f"Employer: {employer}")
        divider()

        if run_all or args.youtube:
            key = resolve_key(
                config, 'youtube_api_key',
                'YouTube Data API key (console.cloud.google.com — enter to skip)',
                quiet=args.quiet
            )
            found_urls += search_youtube(name, employer, key, log)

        if run_all or args.podcasts:
            ln_key = resolve_key(
                config, 'listen_notes_key',
                'Listen Notes API key (listennotes.com/api — enter to skip)',
                quiet=args.quiet
            )
            found_urls += search_listen_notes(name, employer, ln_key, log)

            pi_key = resolve_key(
                config, 'podcast_index_key',
                'Podcast Index API key (podcastindex.org — enter to skip)',
                quiet=args.quiet
            )
            pi_secret = ''
            if pi_key:
                pi_secret = resolve_key(
                    config, 'podcast_index_secret',
                    'Podcast Index API secret',
                    quiet=args.quiet
                )
            found_urls += search_podcast_index(name, pi_key, pi_secret, log)

        if run_all or args.archive:
            found_urls += search_archive(name, employer, log)

        if run_all or args.dorks:
            print_dorks(name, employer, log)

    # ── COMPANY HUNT ──────────────────────────────────────────────────────────
    if args.company:
        found_urls += company_hunt(
            args.company.strip(), config, log, quiet=args.quiet
        )

    # ── SUMMARY ───────────────────────────────────────────────────────────────
    divider()
    info(f"Found {len(found_urls)} downloadable URL(s)")
    for url in found_urls:
        print(f"  {Gr}{url}{Rs}")
    divider()

    # ── DOWNLOAD ──────────────────────────────────────────────────────────────
    if args.download and found_urls:
        label      = (args.target or args.company).replace(' ', '_')
        ts         = time.strftime('%Y%m%d_%H%M%S')
        output_dir = os.path.join(args.output, f"{label}_audio_{ts}")
        download_audio(found_urls, output_dir, quiet=args.quiet)

    # ── EXPORT ────────────────────────────────────────────────────────────────
    label = args.target or args.company
    export_results(log, label, args.output)


if __name__ == '__main__':
    main()
