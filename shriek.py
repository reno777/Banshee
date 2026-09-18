#!/usr/bin/env python3
"""
shriek.py
---------
Extracts all segments for a target speaker across multiple MP3 files
using pyannote speaker diarization.

WORKFLOW:
  Step 1 — Identify which speaker label maps to your person:
    python shriek.py --mode identify --input ./audio

  Step 2 — Extract that speaker from all files:
    python shriek.py --mode extract --input ./audio --speaker SPEAKER_00

  Optional — strip background music/noise before diarizing (either mode):
    python shriek.py --mode identify --input ./audio --denoise

SETUP:
  brew install ffmpeg
  pip install pyannote.audio pydub torch audioop-lts numpy

  Get a free HuggingFace token at https://huggingface.co/settings/tokens
  Accept model terms at:
    https://huggingface.co/pyannote/speaker-diarization-3.1
    https://huggingface.co/pyannote/segmentation-3.0
  Then set: export HF_TOKEN=your_token_here

  --denoise requires Demucs (only if you use that flag):
    pip install demucs
"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

try:
    import numpy as np
    from pyannote.audio import Pipeline
    from pydub import AudioSegment
    import torch
except ImportError as e:
    print(f"[!] Missing dependency: {e}")
    print("    Run: pip install pyannote.audio pydub torch audioop-lts numpy")
    sys.exit(1)


def to_wav_temp(mp3_path: Path) -> Path:
    """Convert MP3 to a temp WAV file before passing to pyannote.

    pyannote's chunked inference expects exact sample counts per window.
    MP3 decoders sometimes produce slightly fewer samples than expected,
    which causes a ValueError inside the pipeline. WAV avoids this entirely.
    The temp file is deleted by the caller immediately after diarization.
    """
    tmp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
    tmp.close()
    subprocess.run(
        ["ffmpeg", "-y", "-i", str(mp3_path), tmp.name],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        check=True,
    )
    return Path(tmp.name)


def isolate_vocals(input_dir: Path) -> Path:
    """Strip background music/noise from every MP3 in input_dir via Demucs.

    Runs Demucs' vocal separation (htdemucs, --two-stems=vocals) on each file
    and writes a vocals-only MP3 of the same name to input_dir/_vocals_only/,
    skipping files already isolated from a previous run. Callers should
    diarize/extract from the returned directory instead of the original —
    background music otherwise confuses pyannote's speaker embeddings too,
    not just the final clip audio.
    """
    if shutil.which("demucs") is None:
        print("[!] Demucs not found.")
        print("    Run: pip install demucs")
        sys.exit(1)

    vocals_dir = input_dir / "_vocals_only"
    vocals_dir.mkdir(exist_ok=True)
    demucs_out = input_dir / "_demucs_tmp"

    for mp3_file in sorted(input_dir.glob("*.mp3")):
        target = vocals_dir / mp3_file.name
        if target.exists():
            print(f"  [*] {mp3_file.name} already isolated, skipping")
            continue

        print(f"  [*] Isolating vocals: {mp3_file.name}")
        subprocess.run(
            ["demucs", "--two-stems=vocals", "-o", str(demucs_out), str(mp3_file)],
            check=True,
        )

        vocals_wav = demucs_out / "htdemucs" / mp3_file.stem / "vocals.wav"
        AudioSegment.from_wav(vocals_wav).export(target, format="mp3")

    shutil.rmtree(demucs_out, ignore_errors=True)
    return vocals_dir


def load_pipeline(hf_token: str) -> Pipeline:
    """Load the pyannote speaker diarization pipeline from HuggingFace.

    The first run downloads ~1GB of model weights and caches them locally.
    Subsequent runs load from cache and are much faster.
    Uses Apple MPS (Metal) acceleration on Apple Silicon if available.
    """
    print("[*] Loading diarization pipeline (first run downloads ~1GB model)...")
    pipeline = Pipeline.from_pretrained(
        "pyannote/speaker-diarization-3.1",
        token=hf_token,
    )
    # MPS = Metal Performance Shaders, Apple Silicon GPU acceleration
    if torch.backends.mps.is_available():
        print("[*] Using Apple MPS (Metal) acceleration")
        pipeline.to(torch.device("mps"))
    else:
        print("[*] Using CPU (no GPU acceleration found)")
    return pipeline


def clean_window_end(target_start: float, target_end: float, speaker: str, turns: list) -> float:
    """Shrink target_end to stop before any other speaker's turn overlaps it.

    pyannote can emit overlapping turns for different speakers when it detects
    simultaneous speech (cross-talk). A window can be fully inside one speaker's
    turn and still contain another speaker's voice if their turns overlap in
    time, so this checks every other-speaker turn in the file, not just the
    target turn's own boundaries.
    """
    window_end = target_end
    for other_start, other_end, other_speaker in turns:
        if other_speaker == speaker:
            continue
        if other_start < window_end and other_end > target_start:
            window_end = min(window_end, max(other_start, target_start))
    return window_end


def verify_single_speaker(pipeline: Pipeline, audio: AudioSegment, start_s: float, end_s: float) -> bool:
    """Re-diarize an isolated candidate window to catch a speaker change
    that the full-file pass smoothed into one long turn.

    Full-file diarization can miss a brief real speaker change inside what
    it labels as one long turn — its clustering step has a lot of context
    to merge across. Re-running the same model on just this short window in
    isolation gives it far less to smooth over, so it's more likely to
    notice if more than one speaker is actually present.
    """
    clip = audio[int(start_s * 1000):int(end_s * 1000)]
    samples = np.array(clip.get_array_of_samples(), dtype=np.float32)
    samples /= float(1 << (8 * clip.sample_width - 1))
    if clip.channels > 1:
        samples = samples.reshape((-1, clip.channels)).T
    else:
        samples = samples.reshape(1, -1)
    waveform = torch.from_numpy(samples)
    sub_diarization = pipeline({"waveform": waveform, "sample_rate": clip.frame_rate}).speaker_diarization
    return len(sub_diarization.labels()) <= 1


def identify_speakers(pipeline: Pipeline, input_dir: Path, sample_duration_ms: int = 6000):
    """Diarize all MP3s and export a short sample clip per unique speaker.

    Prints the full speaker timeline for every file so you can see how
    labels are distributed, then writes one audio sample per speaker to
    _speaker_samples/ so you can listen and match a label to your target.
    For each speaker, its turns are tried longest-first: each candidate window
    is shrunk to exclude any overlapping speech from other speakers, then
    re-diarized in isolation to catch a real speaker change that the
    full-file pass smoothed into one long turn. Only a window that survives
    both checks is exported.
    """
    samples_dir = input_dir / "_speaker_samples"
    samples_dir.mkdir(exist_ok=True)

    sample_duration_s = sample_duration_ms / 1000

    # Keyed by speaker label — stores (audio, clip_start, clip_end, source_filename)
    # for the cleanest, longest clip we can build for that speaker across all files.
    speaker_best_clip: dict[str, tuple[AudioSegment, float, float, str]] = {}
    # Same shape, but only overlap-checked against other turns, not re-verified —
    # used if no candidate for a speaker ever passes re-verification.
    speaker_fallback_clip: dict[str, tuple[AudioSegment, float, float, str]] = {}

    for mp3_file in sorted(input_dir.glob("*.mp3")):
        print(f"\n{'='*60}")
        print(f"  File: {mp3_file.name}")
        print(f"{'='*60}")

        wav = to_wav_temp(mp3_file)
        try:
            diarization = pipeline(str(wav)).speaker_diarization
        finally:
            wav.unlink(missing_ok=True)
        audio = AudioSegment.from_mp3(mp3_file)

        turns = [(turn.start, turn.end, speaker) for turn, _, speaker in diarization.itertracks(yield_label=True)]
        for start, end, speaker in turns:
            print(f"  {speaker}  {start:7.2f}s → {end:7.2f}s  ({end - start:.2f}s)")

        by_speaker: dict[str, list[tuple[float, float]]] = {}
        for start, end, speaker in turns:
            by_speaker.setdefault(speaker, []).append((start, end))

        for speaker, spk_turns in by_speaker.items():
            for t_start, t_end in sorted(spk_turns, key=lambda t: t[1] - t[0], reverse=True):
                window_end = min(t_start + sample_duration_s, t_end)
                window_end = clean_window_end(t_start, window_end, speaker, turns)
                clip_duration = window_end - t_start
                if clip_duration <= 0:
                    continue

                fallback = speaker_fallback_clip.get(speaker)
                if fallback is None or clip_duration > (fallback[2] - fallback[1]):
                    speaker_fallback_clip[speaker] = (audio, t_start, window_end, mp3_file.name)

                if not verify_single_speaker(pipeline, audio, t_start, window_end):
                    print(f"  [!] {speaker} candidate @ {t_start:.1f}s rejected — re-check found more than one speaker")
                    continue

                best = speaker_best_clip.get(speaker)
                if best is None or clip_duration > (best[2] - best[1]):
                    speaker_best_clip[speaker] = (audio, t_start, window_end, mp3_file.name)
                if clip_duration >= sample_duration_s:
                    break  # already found a full-length, re-verified clean window for this speaker

    # Export one short clip per unique speaker so the user can listen and identify
    print(f"\n{'='*60}")
    print(f"  Exporting speaker samples → {samples_dir}/")
    print(f"{'='*60}")

    all_speakers = sorted(set(speaker_best_clip) | set(speaker_fallback_clip))
    for speaker in all_speakers:
        clip_info = speaker_best_clip.get(speaker)
        note = ""
        if clip_info is None:
            clip_info = speaker_fallback_clip[speaker]
            note = "  [!] no window passed re-verification — may still contain cross-talk"

        audio, start_time, end_time, source_file = clip_info
        start_ms = int(start_time * 1000)
        end_ms = int(end_time * 1000)
        sample = audio[start_ms:end_ms]
        sample_path = samples_dir / f"{speaker}_sample.mp3"
        sample.export(sample_path, format="mp3")
        actual_duration = (end_ms - start_ms) / 1000
        print(f"  {speaker} → {sample_path.name}  (from {source_file} @ {start_time:.1f}s, {actual_duration:.1f}s){note}")

    print(f"\n[+] Done. Listen to the samples in:")
    print(f"    {samples_dir.resolve()}")
    print(f"\n    Then run:")
    print(f"    python shriek.py --mode extract --input {input_dir} --speaker <SPEAKER_LABEL>")


def extract_speaker(pipeline: Pipeline, input_dir: Path, speaker_label: str, output_dir: Path):
    """Extract every segment for speaker_label across all MP3s in input_dir.

    Output layout:
      output_dir/clips/                      — one file per segment
      output_dir/<source>_<label>_merged.mp3 — all segments from that source concatenated
      output_dir/ALL_<label>_merged.mp3      — single merged file across all sources

    The ALL_ merged file is the primary output for voice cloning — it gives
    the model the longest possible continuous sample of just the target speaker.
    """
    clips_dir = output_dir / "clips"
    clips_dir.mkdir(parents=True, exist_ok=True)

    all_segments = AudioSegment.empty()
    total_segments = 0
    total_duration_ms = 0

    for mp3_file in sorted(input_dir.glob("*.mp3")):
        print(f"\n{'='*60}")
        print(f"  File: {mp3_file.name}")
        print(f"{'='*60}")

        wav = to_wav_temp(mp3_file)
        try:
            diarization = pipeline(str(wav)).speaker_diarization
        finally:
            wav.unlink(missing_ok=True)
        audio = AudioSegment.from_mp3(mp3_file)

        file_segments = AudioSegment.empty()
        file_segment_count = 0

        for turn, _, speaker in diarization.itertracks(yield_label=True):
            if speaker != speaker_label:
                continue

            start_ms = int(turn.start * 1000)
            end_ms = int(turn.end * 1000)
            segment = audio[start_ms:end_ms]
            duration_ms = end_ms - start_ms

            # Clip filename format: sourcefile_SPEAKER_00_001_12.3s-18.7s.mp3
            clip_name = (
                f"{mp3_file.stem}"
                f"_{speaker_label}"
                f"_{file_segment_count:03d}"
                f"_{turn.start:.1f}s-{turn.end:.1f}s.mp3"
            )
            clip_path = clips_dir / clip_name
            segment.export(clip_path, format="mp3")
            print(f"  [{file_segment_count:03d}] {turn.start:7.2f}s → {turn.end:7.2f}s  ({duration_ms/1000:.2f}s)  → {clip_name}")

            file_segments += segment
            all_segments += segment
            file_segment_count += 1
            total_duration_ms += duration_ms

        if file_segment_count > 0:
            merged_path = output_dir / f"{mp3_file.stem}_{speaker_label}_merged.mp3"
            file_segments.export(merged_path, format="mp3")
            print(f"\n  → Merged ({file_segment_count} segments): {merged_path.name}")
            total_segments += file_segment_count
        else:
            print(f"  (no segments found for {speaker_label} in this file)")

    # Write the final cross-source merged file if any segments were found
    if total_segments > 0:
        final_path = output_dir / f"ALL_{speaker_label}_merged.mp3"
        all_segments.export(final_path, format="mp3")
        print(f"\n{'='*60}")
        print(f"  COMPLETE")
        print(f"  Total segments : {total_segments}")
        print(f"  Total duration : {total_duration_ms/1000:.1f}s ({total_duration_ms/60000:.1f} min)")
        print(f"  Individual clips: {clips_dir.resolve()}/")
        print(f"  Final merged   : {final_path.resolve()}")
        print(f"{'='*60}")
    else:
        print(f"\n[!] No segments found for speaker '{speaker_label}' in any file.")
        print(f"    Run --mode identify to see available speaker labels.")


def main():
    parser = argparse.ArgumentParser(
        description="Extract a target speaker's audio from MP3 files",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument(
        "--mode", choices=["identify", "extract"], required=True,
        help="identify: map speaker labels | extract: pull target speaker",
    )
    parser.add_argument(
        "--input", required=True,
        help="Directory containing MP3 files",
    )
    parser.add_argument(
        "--speaker",
        help="Speaker label to extract (e.g. SPEAKER_00). Required for extract mode.",
    )
    parser.add_argument(
        "--output",
        help="Output directory for extracted audio (default: <input>/extracted)",
    )
    parser.add_argument(
        "--token",
        help="HuggingFace token. Falls back to HF_TOKEN environment variable.",
    )
    parser.add_argument(
        "--sample-duration", type=int, default=6,
        help="Duration in seconds of speaker sample clips in identify mode (default: 6)",
    )
    parser.add_argument(
        "--denoise", action="store_true",
        help="Strip background music/noise via Demucs vocal separation before diarizing",
    )
    args = parser.parse_args()

    # Token can be passed on the CLI or pre-exported as an env var
    hf_token = args.token or os.environ.get("HF_TOKEN")
    if not hf_token:
        print("[!] HuggingFace token required.")
        print("    Option 1: export HF_TOKEN=your_token")
        print("    Option 2: pass --token your_token")
        print("    Get a free token at: https://huggingface.co/settings/tokens")
        sys.exit(1)

    input_dir = Path(args.input)
    if not input_dir.exists() or not input_dir.is_dir():
        print(f"[!] Input directory not found: {input_dir}")
        sys.exit(1)

    mp3_files = list(input_dir.glob("*.mp3"))
    if not mp3_files:
        print(f"[!] No MP3 files found in: {input_dir}")
        sys.exit(1)

    print(f"[*] Found {len(mp3_files)} MP3 file(s) in {input_dir}")

    if args.denoise:
        print("[*] Isolating vocals from background music/noise (Demucs)...")
        input_dir = isolate_vocals(input_dir)
        print(f"[+] Using cleaned audio from: {input_dir}")

    pipeline = load_pipeline(hf_token)

    if args.mode == "identify":
        identify_speakers(pipeline, input_dir, sample_duration_ms=args.sample_duration * 1000)

    elif args.mode == "extract":
        if not args.speaker:
            print("[!] --speaker is required for extract mode")
            print("    Run --mode identify first to see speaker labels")
            sys.exit(1)
        output_dir = Path(args.output) if args.output else input_dir / "extracted"
        extract_speaker(pipeline, input_dir, args.speaker, output_dir)


if __name__ == "__main__":
    main()
