from __future__ import annotations

import logging
import os
import subprocess
import time
import wave
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from google import genai
from google.genai import types

from .config import get_settings
from .media import probe_media_duration
from .models import SubtitleCue

logger = logging.getLogger(__name__)

AVAILABLE_GEMINI_VOICES = [
    {"id": "Charon", "label": "Charon (Warm Pastoral Male)", "gender": "male"},
    {"id": "Fenrir", "label": "Fenrir (Authoritative Preacher Male)", "gender": "male"},
    {"id": "Kore", "label": "Kore (Clear Warm Female)", "gender": "female"},
    {"id": "Aoede", "label": "Aoede (Expressive Narrator Female)", "gender": "female"},
    {"id": "Puck", "label": "Puck (Dynamic Youthful Male)", "gender": "male"},
]


def _save_pcm_wav(wav_path: str, pcm_bytes: bytes, sample_rate: int = 24000) -> None:
    with wave.open(wav_path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)


def _synthesize_utterance_cloud_chirp3(
    text: str,
    voice_name: str,
    out_wav_path: str,
) -> bool:
    """
    Synthesize using Google Cloud TTS Chirp3-HD Gemini Voices (en-US-Chirp3-HD-Charon, etc.),
    billed directly to GCP without AI Studio prepay limits.
    """
    from google.cloud import texttospeech

    tts_client = texttospeech.TextToSpeechClient()
    chirp_voice = f"en-US-Chirp3-HD-{voice_name}"
    response = tts_client.synthesize_speech(
        input=texttospeech.SynthesisInput(text=text),
        voice=texttospeech.VoiceSelectionParams(
            language_code="en-US",
            name=chirp_voice,
        ),
        audio_config=texttospeech.AudioConfig(
            audio_encoding=texttospeech.AudioEncoding.LINEAR16,
            sample_rate_hertz=24000,
        ),
    )
    if response.audio_content:
        with open(out_wav_path, "wb") as f:
            f.write(response.audio_content)
        return True
    return False


def _synthesize_utterance_gemini(
    text: str,
    voice_name: str,
    out_wav_path: str,
    retries: int = 2,
) -> bool:
    """
    Generate 24kHz mono PCM English sermon voiceover using Gemini Voices:
    tries Gemini TTS (Vertex AI / API key) and seamlessly uses Google Cloud Chirp3-HD
    Gemini Voices (en-US-Chirp3-HD-Charon / Kore / Fenrir / Aoede / Puck) on GCP billing.
    """
    settings = get_settings()

    # Fast, ultra-reliable path on Google Cloud: Chirp3-HD Gemini Voices
    if settings.use_vertex_ai and settings.gcp_project_id:
        for attempt in range(1, retries + 1):
            try:
                if _synthesize_utterance_cloud_chirp3(text, voice_name, out_wav_path):
                    return True
            except Exception as err:
                logger.warning(
                    "Cloud Chirp3-HD Gemini voice attempt %d/%d failed: %s",
                    attempt,
                    retries,
                    err,
                )
                if attempt < retries:
                    time.sleep(1.0 * attempt)

    # Direct Gemini TTS model fallback (if GEMINI_API_KEY or Vertex Gemini TTS is enabled)
    client = (
        genai.Client(
            vertexai=True,
            project=settings.gcp_project_id,
            location=settings.vertex_location or "us-central1",
        )
        if (settings.use_vertex_ai and settings.gcp_project_id)
        else genai.Client(api_key=settings.gemini_api_key)
    )
    prompt = (
        "Read the following English sermon translation clearly, warmly, and naturally "
        "like a live church interpreter, with no preamble or commentary:\n"
        f"{text}"
    )

    for attempt in range(1, retries + 1):
        try:
            response = client.models.generate_content(
                model=settings.gemini_tts_model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_modalities=["AUDIO"],
                    speech_config=types.SpeechConfig(
                        voice_config=types.VoiceConfig(
                            prebuilt_voice_config=types.PrebuiltVoiceConfig(
                                voice_name=voice_name
                            )
                        )
                    ),
                ),
            )
            for cand in response.candidates or []:
                for part in (cand.content.parts if cand.content else []) or []:
                    if (
                        part.inline_data
                        and part.inline_data.data
                        and (part.inline_data.mime_type or "").startswith("audio/")
                    ):
                        _save_pcm_wav(out_wav_path, part.inline_data.data, sample_rate=24000)
                        return True
            raise RuntimeError("Gemini TTS returned no audio payload.")
        except Exception as err:
            logger.warning(
                "Gemini TTS attempt %d/%d failed for '%s...': %s",
                attempt,
                retries,
                text[:40],
                err,
            )
            if attempt < retries:
                time.sleep(1.5 * attempt)
    return False


def _group_cues_for_natural_dubbing(
    cues: List[SubtitleCue], max_gap_sec: float = 0.65, max_group_sec: float = 10.5
) -> List[Tuple[float, float, str]]:
    """
    Merge closely consecutive English cues into natural spoken phrases (<= ~10.5s)
    so Gemini TTS sounds like a fluid human interpreter rather than choppy 2-second clips,
    while keeping tight timestamp synchronization with the video.
    """
    groups: List[Tuple[float, float, str]] = []
    buf_start: Optional[float] = None
    buf_end: float = 0.0
    buf_texts: List[str] = []

    for cue in cues:
        text = " ".join((cue.en or "").replace("\n", " ").split()).strip()
        if not text:
            continue
        if buf_start is None:
            buf_start = cue.start
            buf_end = cue.end
            buf_texts = [text]
            continue

        gap = cue.start - buf_end
        projected_dur = cue.end - buf_start
        prev_ends_sentence = buf_texts[-1].endswith((".", "!", "?"))

        if (
            gap <= max_gap_sec
            and projected_dur <= max_group_sec
            and not (prev_ends_sentence and (buf_end - buf_start) >= 4.0)
        ):
            buf_end = cue.end
            buf_texts.append(text)
        else:
            groups.append((buf_start, buf_end, " ".join(buf_texts)))
            buf_start = cue.start
            buf_end = cue.end
            buf_texts = [text]

    if buf_start is not None and buf_texts:
        groups.append((buf_start, buf_end, " ".join(buf_texts)))

    return groups


def _fit_clip_to_window(raw_wav: str, fitted_wav: str, max_duration: float) -> float:
    """
    Trim silence from Gemini TTS output and gently speed up (up to 1.32x) if needed
    so dubbed speech never collides with the next spoken phrase.
    """
    trimmed_wav = raw_wav.replace(".wav", "_trim.wav")
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            raw_wav,
            "-af",
            "silenceremove=start_periods=1:start_silence=0.05:start_threshold=-45dB,areverse,silenceremove=start_periods=1:start_silence=0.05:start_threshold=-45dB,areverse",
            "-ar",
            "24000",
            "-ac",
            "1",
            trimmed_wav,
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    src = trimmed_wav if os.path.exists(trimmed_wav) and os.path.getsize(trimmed_wav) > 1024 else raw_wav
    dur = probe_media_duration(src)
    tempo = 1.0
    if max_duration > 0.4 and dur > max_duration:
        tempo = min(1.32, max(1.0, dur / max_duration))

    if tempo > 1.02:
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i",
                src,
                "-af",
                f"atempo={tempo:.3f}",
                "-ar",
                "24000",
                "-ac",
                "1",
                fitted_wav,
            ],
            capture_output=True,
            text=True,
            check=True,
        )
    else:
        os.replace(src, fitted_wav)

    for p in (trimmed_wav,):
        if os.path.exists(p) and p != fitted_wav:
            try:
                os.remove(p)
            except OSError:
                pass

    return probe_media_duration(fitted_wav)


def should_dub_cue(cue: SubtitleCue) -> bool:
    """
    Ijambo Auto-Dub ONLY dubs Kinyarwanda/Kirundi/Kinyamulenge cues ("rw-RW").
    French ("fr-FR") and English ("en-US") speech are subtitled but NEVER dubbed,
    preserving the speaker's authentic French/English voice in the clip.
    """
    if not (cue.en or "").strip():
        return False
    lang = (cue.detected_language or "rw-RW").strip().lower()
    return lang in ("", "rw", "rw-rw", "kin", "rn", "rn-bi")


def generate_synced_dub_track(
    cues: List[SubtitleCue],
    total_video_duration: float,
    work_dir: str,
    voice_name: str = "Charon",
    on_status: Optional[Callable[[str, int], None]] = None,
) -> Optional[str]:
    """
    Generate a full-length synchronized English Ijambo Auto-Dub MP3 track.
    ONLY Kinyarwanda cues are dubbed; French and English cues remain silent on the dub track
    so the original French/English speech plays through untouched at 100% volume.
    """
    en_cues = [c for c in cues if should_dub_cue(c)]
    if not en_cues:
        return None

    dub_dir = os.path.join(work_dir, "dub_segments")
    Path(dub_dir).mkdir(parents=True, exist_ok=True)

    groups = _group_cues_for_natural_dubbing(en_cues)
    if not groups:
        return None

    if on_status:
        on_status(
            f"Generating Ijambo Auto-Dub voiceover ({voice_name}) for {len(groups)} spoken segments...",
            82,
        )

    # Compute hard stop boundaries from ALL cues (including French/English non-dubbed cues)
    # so a Kinyarwanda dub segment NEVER bleeds into a following French or English utterance.
    all_cue_starts = sorted(float(c.start) for c in cues)

    # Synthesize with bounded concurrency (respecting Gemini TTS rate limits cleanly)
    synthesized: List[Tuple[int, float, float, float, str]] = []
    max_workers = 3

    def _task(idx: int, start_s: float, end_s: float, text: str) -> Optional[Tuple[int, float, float, float, str]]:
        raw_wav = os.path.join(dub_dir, f"seg_{idx:04d}_raw.wav")
        fitted_wav = os.path.join(dub_dir, f"seg_{idx:04d}.wav")
        ok = _synthesize_utterance_gemini(text, voice_name=voice_name, out_wav_path=raw_wav)
        if not ok or not os.path.exists(raw_wav):
            return None
        # Cap window before the next cue of ANY language (including FR/EN) so original FR/EN speech is 100% untouched
        next_group_start = groups[idx + 1][0] if idx + 1 < len(groups) else total_video_duration
        next_any_start = next((s for s in all_cue_starts if s >= end_s - 0.05), total_video_duration)
        hard_end = min(next_group_start, next_any_start)
        available_window = max(0.8, (hard_end - start_s) - 0.08)
        _fit_clip_to_window(raw_wav, fitted_wav, max_duration=available_window)
        try:
            os.remove(raw_wav)
        except OSError:
            pass
        return (idx, start_s, end_s, hard_end, fitted_wav)

    completed = 0
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = [
            pool.submit(_task, i, s, e, txt)
            for i, (s, e, txt) in enumerate(groups)
        ]
        for fut in as_completed(futures):
            completed += 1
            res = fut.result()
            if res is not None:
                synthesized.append(res)
            if on_status and completed % max(1, len(groups) // 5) == 0:
                pct = min(92, 82 + int((completed / len(groups)) * 10))
                on_status(
                    f"Generating Ijambo Auto-Dub voiceover ({completed}/{len(groups)} segments)...",
                    pct,
                )

    if not synthesized:
        logger.warning("No Gemini TTS segments were synthesized; skipping dub track.")
        return None

    synthesized.sort(key=lambda item: item[0])

    # Assemble into one full-duration MP3 using pure numpy PCM placement (O(N), zero FFmpeg filter_complex input limit!)
    import numpy as np

    sample_rate = 24000
    total_samples = max(1, int(round((total_video_duration + 0.5) * sample_rate)))
    timeline = np.zeros(total_samples, dtype=np.float32)

    for _, start_s, _, hard_end, wav_path in synthesized:
        with wave.open(wav_path, "rb") as wf:
            frames = wf.readframes(wf.getnframes())
            clip = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
        pos = int(round(start_s * sample_rate))
        if pos >= total_samples:
            continue
        max_end_pos = min(total_samples, int(round(max(start_s + 0.2, hard_end - 0.04) * sample_rate)))
        end_pos = min(max_end_pos, pos + len(clip))
        seg_len = end_pos - pos
        if seg_len <= 0:
            continue
        placed = clip[:seg_len].copy()
        fade_n = min(int(0.03 * sample_rate), seg_len)
        if fade_n > 1:
            placed[-fade_n:] *= np.linspace(1.0, 0.0, fade_n, dtype=np.float32)
        timeline[pos:end_pos] += placed

    # Soft peak normalize so speech is rich, broadcast-ready, and never clips
    peak = float(np.max(np.abs(timeline)))
    if peak > 0.95:
        timeline = timeline * (0.92 / peak)

    stitched_wav = os.path.join(work_dir, "dub_en_full.wav")
    pcm_i16 = np.clip(timeline * 32767.0, -32768, 32767).astype(np.int16)
    _save_pcm_wav(stitched_wav, pcm_i16.tobytes(), sample_rate=sample_rate)

    out_mp3 = os.path.join(work_dir, "dub_en.mp3")
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            stitched_wav,
            "-c:a",
            "libmp3lame",
            "-b:a",
            "128k",
            "-ar",
            "24000",
            "-ac",
            "1",
            out_mp3,
        ],
        capture_output=True,
        text=True,
        check=True,
    )

    try:
        os.remove(stitched_wav)
    except OSError:
        pass

    return out_mp3


def render_export_mp4(
    source_video_path: str,
    dub_mp3_path: Optional[str],
    cues: List[SubtitleCue],
    out_mp4_path: str,
    include_dub: bool = True,
    duck_volume: float = 0.14,
) -> str:
    """
    Produce a standalone downloadable / YouTube-ready MP4:
    - include_dub=False: fast stream-copied MP4 with original audio intact.
    - include_dub=True: mixes Ijambo Auto-Dub over original audio using dynamic ducking
      (original volume ducks to ~14% ONLY during dubbed Kinyarwanda cues and returns to
      100% during French, English, and non-dubbed segments so French/English speech stays crystal clear).
    """
    if not include_dub or not dub_mp3_path or not os.path.exists(dub_mp3_path):
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i",
                source_video_path,
                "-c",
                "copy",
                "-movflags",
                "+faststart",
                out_mp4_path,
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        return out_mp4_path

    # Compute exact dubbed intervals (Kinyarwanda cues only), merged when <0.7s apart
    dubbed_intervals: List[Tuple[float, float]] = []
    for c in sorted((c for c in cues if should_dub_cue(c)), key=lambda x: x.start):
        s = max(0.0, float(c.start) - 0.12)
        e = float(c.end) + 0.12
        if dubbed_intervals and s <= dubbed_intervals[-1][1] + 0.70:
            dubbed_intervals[-1] = (dubbed_intervals[-1][0], max(dubbed_intervals[-1][1], e))
        else:
            dubbed_intervals.append((s, e))

    if not dubbed_intervals:
        return render_export_mp4(
            source_video_path, None, cues, out_mp4_path, include_dub=False
        )

    # Mix dynamically ducked original audio + dub track in pure Python/numpy (handles unlimited cues cleanly!)
    import numpy as np

    work_dir = os.path.dirname(out_mp4_path)
    orig_wav = os.path.join(work_dir, "_exp_orig.wav")
    dub_wav = os.path.join(work_dir, "_exp_dub.wav")
    mixed_wav = os.path.join(work_dir, "_exp_mixed.wav")

    try:
        sr = 44100
        subprocess.run(
            ["ffmpeg", "-y", "-i", source_video_path, "-vn", "-ac", "1", "-ar", str(sr), "-c:a", "pcm_s16le", orig_wav],
            capture_output=True,
            text=True,
            check=True,
        )
        subprocess.run(
            ["ffmpeg", "-y", "-i", dub_mp3_path, "-vn", "-ac", "1", "-ar", str(sr), "-c:a", "pcm_s16le", dub_wav],
            capture_output=True,
            text=True,
            check=True,
        )

        with wave.open(orig_wav, "rb") as wf:
            orig = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
        with wave.open(dub_wav, "rb") as wf:
            dub = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0

        n = len(orig)
        gain = np.ones(n, dtype=np.float32)
        fade_samples = int(0.18 * sr)
        for s_sec, e_sec in dubbed_intervals:
            s_i = max(0, min(n, int(round(s_sec * sr))))
            e_i = max(0, min(n, int(round(e_sec * sr))))
            if e_i <= s_i:
                continue
            gain[s_i:e_i] = duck_volume
            # Smooth linear fade-down before and fade-up after dubbed Kinyarwanda span
            fs = max(0, s_i - fade_samples)
            if s_i > fs:
                gain[fs:s_i] = np.minimum(
                    gain[fs:s_i], np.linspace(1.0, duck_volume, s_i - fs, dtype=np.float32)
                )
            fe = min(n, e_i + fade_samples)
            if fe > e_i:
                gain[e_i:fe] = np.minimum(
                    gain[e_i:fe], np.linspace(duck_volume, 1.0, fe - e_i, dtype=np.float32)
                )

        mixed = orig * gain
        copy_len = min(n, len(dub))
        mixed[:copy_len] += dub[:copy_len] * 1.0
        peak = float(np.max(np.abs(mixed))) if n else 0.0
        if peak > 0.96:
            mixed = mixed * (0.94 / peak)

        pcm = np.clip(mixed * 32767.0, -32768, 32767).astype(np.int16)
        _save_pcm_wav(mixed_wav, pcm.tobytes(), sample_rate=sr)

        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i",
                source_video_path,
                "-i",
                mixed_wav,
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                "-b:a",
                "160k",
                "-movflags",
                "+faststart",
                "-shortest",
                out_mp4_path,
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        return out_mp4_path
    finally:
        for p in (orig_wav, dub_wav, mixed_wav):
            if os.path.exists(p):
                try:
                    os.remove(p)
                except OSError:
                    pass
