from __future__ import annotations

import html
import json
import logging
import os
import re
import subprocess
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from urllib.parse import parse_qs, unquote, urlparse

import numpy as np
import requests

from .config import get_settings

logger = logging.getLogger(__name__)

TARGET_SAMPLE_RATE = 16000


@dataclass
class SpeechSegment:
    """Maps a speech slice between the original video and the compacted VAD audio."""

    orig_start: float
    orig_end: float
    compact_start: float
    compact_end: float


@dataclass
class PreparedAudio:
    duration_seconds: float
    raw_mono_wav_path: str
    upload_audio_path: str
    speech_seconds: float
    trimmed_seconds: float
    segments: List[SpeechSegment]
    used_vad: bool


def probe_media_duration(media_path: str) -> float:
    """Return exact duration in seconds using ffprobe."""
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "json",
        media_path,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    data = json.loads(res.stdout or "{}")
    dur = float(data.get("format", {}).get("duration", 0.0) or 0.0)
    if dur <= 0:
        raise ValueError(f"Could not determine media duration for {media_path}")
    return dur


GOOGLE_DRIVE_ALLOWED_HOSTS = {
    "drive.google.com",
    "drive.usercontent.google.com",
    "docs.google.com",
}
GOOGLE_DRIVE_FILE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{10,120}$")
ALLOWED_VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".m4v"}


def extract_google_drive_file_id(drive_url: str) -> str:
    """
    Parse a Google Drive file share/download URL and return its file ID.
    Raises ValueError with a user-friendly message if the URL is invalid or unsupported.
    """
    raw = (drive_url or "").strip()
    if not raw:
        raise ValueError("Please paste a Google Drive video share link.")

    parsed = urlparse(raw)
    host = (parsed.hostname or "").lower()

    if "youtube.com" in host or "youtu.be" in host:
        raise ValueError(
            "YouTube links cannot be downloaded directly under YouTube policy. "
            "Export your own video from YouTube Studio (Content → ⋮ → Download) and upload the MP4, "
            "or paste a Google Drive share link instead."
        )

    if host not in GOOGLE_DRIVE_ALLOWED_HOSTS:
        raise ValueError(
            "Please paste a valid Google Drive file link (for example, "
            "https://drive.google.com/file/d/.../view?usp=sharing)."
        )

    path = parsed.path or ""
    if "/folders/" in path:
        raise ValueError(
            "That looks like a Google Drive folder link. Please share and paste a link to a single video file."
        )

    # Match /file/d/<id> or /file/u/0/d/<id>
    m = re.search(r"/d/([A-Za-z0-9_-]{10,120})(?:/|$)", path)
    if m:
        return m.group(1)

    # Match ?id=<id> (open, uc, usercontent download)
    qs = parse_qs(parsed.query)
    for cand in qs.get("id", []):
        cand = cand.strip()
        if GOOGLE_DRIVE_FILE_ID_RE.match(cand):
            return cand

    raise ValueError(
        "Could not find a Google Drive file ID in that link. "
        "In Google Drive, right-click the video → Share → Copy link."
    )


def _filename_from_content_disposition(header_val: str) -> Optional[str]:
    if not header_val:
        return None
    # RFC 5987 filename*=UTF-8''...
    m_star = re.search(r"filename\*\s*=\s*(?:UTF-8''|utf-8'')([^;\r\n]+)", header_val)
    if m_star:
        name = unquote(m_star.group(1).strip().strip('"'))
        if name:
            return os.path.basename(name)
    m = re.search(r'filename\s*=\s*"([^"]+)"', header_val)
    if m:
        return os.path.basename(m.group(1).strip())
    m_plain = re.search(r"filename\s*=\s*([^;\r\n]+)", header_val)
    if m_plain:
        return os.path.basename(m_plain.group(1).strip().strip('"'))
    return None


def _parse_drive_confirm_form(html_text: str) -> Optional[Tuple[str, Dict[str, str]]]:
    """
    Parse Google Drive's large-file virus-scan confirmation HTML form, if present.
    Returns (action_url, query_params) or None.
    """
    form_match = re.search(
        r'<form[^>]+id=["\']download-form["\'][^>]*action=["\']([^"\']+)["\'][^>]*>(.*?)</form>',
        html_text,
        re.IGNORECASE | re.DOTALL,
    )
    if not form_match:
        form_match = re.search(
            r'<form[^>]+action=["\'](https://drive\.usercontent\.google\.com/download[^"\']*)["\'][^>]*>(.*?)</form>',
            html_text,
            re.IGNORECASE | re.DOTALL,
        )
    if not form_match:
        return None

    action_url = html.unescape(form_match.group(1))
    form_body = form_match.group(2)
    params: Dict[str, str] = {}
    for inp in re.finditer(r"<input\b[^>]*>", form_body, re.IGNORECASE):
        tag = inp.group(0)
        name_m = re.search(r'name=["\']([^"\']+)["\']', tag, re.IGNORECASE)
        val_m = re.search(r'value=["\']([^"\']*)["\']', tag, re.IGNORECASE)
        if name_m:
            params[html.unescape(name_m.group(1))] = (
                html.unescape(val_m.group(1)) if val_m else ""
            )
    if not params:
        return None
    return action_url, params


def download_google_drive_video(
    drive_url: str,
    out_dir: str,
    max_bytes: Optional[int] = None,
    clip_start: Optional[float] = None,
    clip_end: Optional[float] = None,
) -> Tuple[str, str]:
    """
    Download a shared video file from Google Drive ("Anyone with the link")
    and optionally trim to [clip_start, clip_end].
    Returns (video_path, video_title).
    """
    file_id = extract_google_drive_file_id(drive_url)
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    limit_bytes = max_bytes or (get_settings().max_upload_mb * 1024 * 1024)

    session = requests.Session()
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        )
    }

    primary_url = "https://drive.usercontent.google.com/download"
    resp = session.get(
        primary_url,
        params={"id": file_id, "export": "download", "confirm": "t"},
        headers=headers,
        stream=True,
        allow_redirects=True,
        timeout=(20, 120),
    )

    try:
        if resp.status_code == 404:
            raise RuntimeError(
                "Google Drive file not found. Check that the link is complete and the file has not been deleted."
            )
        if resp.status_code in (401, 403):
            raise RuntimeError(
                "This Google Drive file is not publicly accessible. "
                "In Google Drive, open Share → General access → Anyone with the link (Viewer), then try again."
            )

        content_type = (resp.headers.get("Content-Type") or "").lower()
        final_host = (urlparse(resp.url).hostname or "").lower()

        # Handle HTML responses (either large-file virus-scan confirmation form or private/error page)
        if "text/html" in content_type or final_host == "accounts.google.com":
            body_text = resp.text[:250_000]
            resp.close()

            if final_host == "accounts.google.com" or any(
                marker in body_text.lower()
                for marker in (
                    "you need access",
                    "request access",
                    "serviceLogin".lower(),
                    "sign in to continue",
                )
            ):
                raise RuntimeError(
                    "This Google Drive file is private. In Google Drive, click Share → General access → "
                    "Anyone with the link (Viewer), then try again."
                )

            if "too many users have viewed or downloaded" in body_text.lower() or "download quota" in body_text.lower():
                raise RuntimeError(
                    "Google Drive temporarily rate-limited downloads for this file. "
                    "Please download the MP4 to your device and use 'Upload Video File' instead."
                )

            confirm_form = _parse_drive_confirm_form(body_text)
            if not confirm_form:
                raise RuntimeError(
                    "Google Drive did not return a downloadable video file. "
                    "Make sure the file is shared as 'Anyone with the link (Viewer)' and points to a video file."
                )

            action_url, form_params = confirm_form
            resp = session.get(
                action_url,
                params=form_params,
                headers=headers,
                stream=True,
                allow_redirects=True,
                timeout=(20, 120),
            )
            content_type = (resp.headers.get("Content-Type") or "").lower()
            if resp.status_code != 200 or "text/html" in content_type:
                raise RuntimeError(
                    "Google Drive blocked or declined the file download after confirmation. "
                    "Make sure sharing is set to 'Anyone with the link (Viewer)', or upload the file directly."
                )

        if resp.status_code != 200:
            raise RuntimeError(
                f"Google Drive returned HTTP {resp.status_code}. Check that the file is shared publicly."
            )

        content_len_hdr = resp.headers.get("Content-Length")
        if content_len_hdr and content_len_hdr.isdigit() and int(content_len_hdr) > limit_bytes:
            raise RuntimeError(
                f"Google Drive file exceeds the {limit_bytes // (1024 * 1024)} MB limit."
            )

        orig_filename = _filename_from_content_disposition(
            resp.headers.get("Content-Disposition") or ""
        )
        ext = Path(orig_filename or "drive_sermon.mp4").suffix.lower()
        if ext not in ALLOWED_VIDEO_EXTENSIONS:
            if "quicktime" in content_type:
                ext = ".mov"
            elif "webm" in content_type:
                ext = ".webm"
            elif "matroska" in content_type:
                ext = ".mkv"
            else:
                ext = ".mp4"

        title = (
            Path(orig_filename).stem.strip()
            if orig_filename and Path(orig_filename).stem.strip()
            else "Google Drive Sermon"
        )

        raw_path = os.path.join(out_dir, f"drive_source{ext}")
        total_written = 0
        with open(raw_path, "wb") as out_f:
            for chunk in resp.iter_content(chunk_size=1024 * 1024):
                if not chunk:
                    continue
                total_written += len(chunk)
                if total_written > limit_bytes:
                    out_f.close()
                    try:
                        os.remove(raw_path)
                    except OSError:
                        pass
                    raise RuntimeError(
                        f"Google Drive file exceeds the {limit_bytes // (1024 * 1024)} MB limit."
                    )
                out_f.write(chunk)
    finally:
        try:
            resp.close()
        except Exception:
            pass

    if total_written < 10_000:
        raise RuntimeError(
            "The downloaded Google Drive file is too small to be a valid video. "
            "Check that the link points to a video file shared as 'Anyone with the link'."
        )

    # Validate media integrity with ffprobe before entering the rest of the pipeline
    try:
        probe_media_duration(raw_path)
    except Exception as exc:
        raise RuntimeError(
            "The Google Drive file could not be read as a valid video (.mp4, .mov, .mkv, or .webm). "
            f"(Details: {str(exc)[:140]})"
        )

    if clip_start is not None or clip_end is not None:
        clipped_path = os.path.join(out_dir, "drive_clipped.mp4")
        ff_cmd = ["ffmpeg", "-y"]
        if clip_start is not None and clip_start > 0:
            ff_cmd.extend(["-ss", f"{clip_start:.3f}"])
        ff_cmd.extend(["-i", raw_path])
        if clip_end is not None and clip_end > (clip_start or 0.0):
            ff_cmd.extend(["-t", f"{clip_end - (clip_start or 0.0):.3f}"])
        ff_cmd.extend(
            [
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "25",
                "-c:a",
                "aac",
                "-b:a",
                "128k",
                "-movflags",
                "+faststart",
                clipped_path,
            ]
        )
        subprocess.run(ff_cmd, capture_output=True, text=True, check=True)
        try:
            os.remove(raw_path)
        except OSError:
            pass
        return clipped_path, title

    return raw_path, title


def extract_mono_speech_audio(video_path: str, work_dir: str) -> PreparedAudio:
    """
    Stage 1: Audio Extraction, Billing Protection & Music-Robust Silero VAD.
    1. Downmixes strictly to 1-channel mono (-ac 1) at 16 kHz (never stereo, protecting STT billing).
    2. Applies voice-band conditioning (highpass 100Hz, lowpass 7.6kHz, FFT denoise, dynamic speech norm)
       so worship pads, organ bass, and hall reverb do not drown out spoken Kinyarwanda or trigger false VAD.
    3. Runs Silero VAD (ONNX) to remove pure silence, applause, and instrumental music stretches while
       recording exact compressed->original timestamp mappings.
    4. Encodes final compacted mono audio to 16 kHz mono FLAC for fast, lossless GCS upload.
    """
    Path(work_dir).mkdir(parents=True, exist_ok=True)
    duration = probe_media_duration(video_path)

    raw_mono_wav = os.path.join(work_dir, "audio_16k_mono.wav")
    speech_enhanced_wav = os.path.join(work_dir, "audio_16k_mono_speech.wav")

    # Clean 16 kHz mono WAV (faithful voice for STT)
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            video_path,
            "-vn",
            "-ac",
            "1",
            "-ar",
            str(TARGET_SAMPLE_RATE),
            "-c:a",
            "pcm_s16le",
            raw_mono_wav,
        ],
        capture_output=True,
        text=True,
        check=True,
    )

    # Gentle voice-band conditioning for 16 kHz mono audio:
    # Avoid destructive FFT subtraction (afftdn) which can smear speech over soft church keyboard pads.
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            raw_mono_wav,
            "-af",
            "highpass=f=85,lowpass=f=7600,loudnorm=I=-16:TP=-1.5:LRA=11",
            "-ac",
            "1",
            "-ar",
            str(TARGET_SAMPLE_RATE),
            "-c:a",
            "pcm_s16le",
            speech_enhanced_wav,
        ],
        capture_output=True,
        text=True,
        check=True,
    )

    # Run Silero VAD (ONNX) on enhanced mono audio to find true speech intervals
    speech_windows, used_vad = detect_speech_segments_silero(
        speech_enhanced_wav, duration
    )

    compact_flac = os.path.join(work_dir, "audio_compact_mono.flac")
    spacer_sec = 0.50

    if not speech_windows:
        # Fallback if VAD found nothing (e.g. very quiet recording): keep full conditioned mono audio
        segments = [
            SpeechSegment(
                orig_start=0.0,
                orig_end=duration,
                compact_start=0.0,
                compact_end=duration,
            )
        ]
        _wav_to_mono_flac(speech_enhanced_wav, compact_flac)
        return PreparedAudio(
            duration_seconds=duration,
            raw_mono_wav_path=raw_mono_wav,
            upload_audio_path=compact_flac,
            speech_seconds=duration,
            trimmed_seconds=0.0,
            segments=segments,
            used_vad=False,
        )

    # Read enhanced PCM samples and stitch only speech windows separated by 0.5s silence spacers
    samples = _read_wav_int16(speech_enhanced_wav)
    spacer = np.zeros(int(spacer_sec * TARGET_SAMPLE_RATE), dtype=np.int16)

    chunks: List[np.ndarray] = []
    segments: List[SpeechSegment] = []
    compact_cursor = 0.0
    total_speech = 0.0

    for idx, (orig_start, orig_end) in enumerate(speech_windows):
        s_idx = max(0, int(round(orig_start * TARGET_SAMPLE_RATE)))
        e_idx = min(len(samples), int(round(orig_end * TARGET_SAMPLE_RATE)))
        if e_idx <= s_idx:
            continue

        slice_audio = samples[s_idx:e_idx]
        slice_dur = len(slice_audio) / float(TARGET_SAMPLE_RATE)

        if idx > 0:
            chunks.append(spacer)
            compact_cursor += spacer_sec

        segments.append(
            SpeechSegment(
                orig_start=round(s_idx / float(TARGET_SAMPLE_RATE), 4),
                orig_end=round(e_idx / float(TARGET_SAMPLE_RATE), 4),
                compact_start=round(compact_cursor, 4),
                compact_end=round(compact_cursor + slice_dur, 4),
            )
        )
        chunks.append(slice_audio)
        compact_cursor += slice_dur
        total_speech += slice_dur

    compact_wav = os.path.join(work_dir, "audio_compact_mono.wav")
    stitched = np.concatenate(chunks) if chunks else samples
    _write_wav_int16(compact_wav, stitched, TARGET_SAMPLE_RATE)
    _wav_to_mono_flac(compact_wav, compact_flac)

    try:
        os.remove(compact_wav)
    except OSError:
        pass

    trimmed = max(0.0, duration - total_speech)
    return PreparedAudio(
        duration_seconds=duration,
        raw_mono_wav_path=raw_mono_wav,
        upload_audio_path=compact_flac,
        speech_seconds=round(total_speech, 2),
        trimmed_seconds=round(trimmed, 2),
        segments=segments,
        used_vad=used_vad,
    )


def map_compact_time_to_original(
    compact_sec: float, segments: List[SpeechSegment]
) -> float:
    """Map a timestamp from VAD-compacted audio back to exact original video time."""
    if not segments:
        return max(0.0, compact_sec)

    for seg in segments:
        if seg.compact_start <= compact_sec <= seg.compact_end:
            offset = compact_sec - seg.compact_start
            return round(min(seg.orig_end, seg.orig_start + offset), 3)
        if compact_sec < seg.compact_start:
            # Fell inside spacer just before this segment; snap cleanly to start
            return round(seg.orig_start, 3)

    last = segments[-1]
    return round(last.orig_end, 3)


def detect_speech_segments_silero(
    wav_path: str,
    total_duration: float,
    threshold: float = 0.35,
    min_speech_sec: float = 0.40,
    min_silence_sec: float = 1.80,
    speech_pad_sec: float = 0.45,
    merge_gap_sec: float = 1.80,
) -> Tuple[List[Tuple[float, float]], bool]:
    """
    Run Silero VAD ONNX model on 16kHz mono WAV.
    Falls back to adaptive voice-band RMS gating if ONNX model is unavailable.
    Returns (list of (start_sec, end_sec), used_silero_onnx).
    """
    settings = get_settings()
    model_path = _resolve_silero_onnx(settings.silero_onnx_path)
    samples_i16 = _read_wav_int16(wav_path)
    audio_f32 = samples_i16.astype(np.float32) / 32768.0

    if model_path and os.path.exists(model_path):
        try:
            probs = _run_silero_onnx_probs(model_path, audio_f32)
            windows = _probs_to_windows(
                probs=probs,
                frame_sec=512 / float(TARGET_SAMPLE_RATE),
                total_duration=total_duration,
                threshold=threshold,
                min_speech_sec=min_speech_sec,
                min_silence_sec=min_silence_sec,
                speech_pad_sec=speech_pad_sec,
                merge_gap_sec=merge_gap_sec,
            )
            return windows, True
        except Exception as exc:
            logger.warning("Silero ONNX VAD failed (%s); falling back to energy VAD.", exc)

    # Adaptive RMS fallback (never drops speech if ONNX is missing)
    frame_size = 512
    num_frames = len(audio_f32) // frame_size
    if num_frames == 0:
        return [(0.0, total_duration)], False

    frames = audio_f32[: num_frames * frame_size].reshape(num_frames, frame_size)
    rms = np.sqrt(np.mean(frames * frames, axis=1) + 1e-10)
    noise_floor = float(np.percentile(rms, 20))
    speech_thresh = max(0.015, noise_floor * 2.2)
    probs = np.clip((rms - noise_floor) / max(speech_thresh, 1e-5), 0.0, 1.0)
    windows = _probs_to_windows(
        probs=probs,
        frame_sec=frame_size / float(TARGET_SAMPLE_RATE),
        total_duration=total_duration,
        threshold=0.50,
        min_speech_sec=min_speech_sec,
        min_silence_sec=min_silence_sec,
        speech_pad_sec=speech_pad_sec,
        merge_gap_sec=merge_gap_sec,
    )
    return windows, False


def _resolve_silero_onnx(configured_path: str) -> Optional[str]:
    candidates = [
        configured_path,
        os.path.join(os.path.dirname(__file__), "..", "models", "silero_vad.onnx"),
        os.path.join(os.getcwd(), "models", "silero_vad.onnx"),
    ]
    for path in candidates:
        if path and os.path.exists(path):
            return path
    return None


def _run_silero_onnx_probs(model_path: str, audio_f32: np.ndarray) -> np.ndarray:
    import onnxruntime as ort

    sess_opts = ort.SessionOptions()
    sess_opts.intra_op_num_threads = 1
    sess_opts.inter_op_num_threads = 1
    session = ort.InferenceSession(
        model_path, sess_options=sess_opts, providers=["CPUExecutionProvider"]
    )

    input_names = {inp.name for inp in session.get_inputs()}
    window_size = 512
    context_size = 64
    sr = np.array(TARGET_SAMPLE_RATE, dtype=np.int64)

    n_windows = len(audio_f32) // window_size
    probs = np.zeros(n_windows, dtype=np.float32)

    if "state" in input_names:
        # Silero VAD v5 ONNX signature: input (1, 576), state (2, 1, 128), sr ()
        state = np.zeros((2, 1, 128), dtype=np.float32)
        context = np.zeros((1, context_size), dtype=np.float32)
        for i in range(n_windows):
            chunk = audio_f32[i * window_size : (i + 1) * window_size].reshape(1, -1)
            x = np.concatenate([context, chunk], axis=1)
            out, state = session.run(None, {"input": x, "state": state, "sr": sr})
            probs[i] = float(out[0][0])
            context = chunk[:, -context_size:]
    else:
        # Silero VAD v4 ONNX signature: input (1, 512), h (2, 1, 64), c (2, 1, 64), sr
        h = np.zeros((2, 1, 64), dtype=np.float32)
        c = np.zeros((2, 1, 64), dtype=np.float32)
        for i in range(n_windows):
            chunk = audio_f32[i * window_size : (i + 1) * window_size].reshape(1, -1)
            out, h, c = session.run(None, {"input": chunk, "h": h, "c": c, "sr": sr})
            probs[i] = float(out[0][0])

    return probs


def _probs_to_windows(
    probs: np.ndarray,
    frame_sec: float,
    total_duration: float,
    threshold: float,
    min_speech_sec: float,
    min_silence_sec: float,
    speech_pad_sec: float,
    merge_gap_sec: float,
) -> List[Tuple[float, float]]:
    neg_threshold = max(0.15, threshold - 0.15)
    min_silence_frames = max(1, int(round(min_silence_sec / frame_sec)))

    triggered = False
    speech_start = 0
    silence_count = 0
    raw_windows: List[Tuple[float, float]] = []

    for i, p in enumerate(probs):
        if p >= threshold and not triggered:
            triggered = True
            speech_start = i
            silence_count = 0
        elif triggered:
            if p < neg_threshold:
                silence_count += 1
                if silence_count >= min_silence_frames:
                    end_frame = i - silence_count + 1
                    s = max(0.0, speech_start * frame_sec - speech_pad_sec)
                    e = min(total_duration, end_frame * frame_sec + speech_pad_sec)
                    if (e - s) >= min_speech_sec:
                        raw_windows.append((s, e))
                    triggered = False
                    silence_count = 0
            else:
                silence_count = 0

    if triggered:
        s = max(0.0, speech_start * frame_sec - speech_pad_sec)
        e = min(total_duration, len(probs) * frame_sec + speech_pad_sec)
        if (e - s) >= min_speech_sec:
            raw_windows.append((s, e))

    # Merge nearby segments so natural sermon pauses aren't over-fragmented
    merged: List[Tuple[float, float]] = []
    for s, e in raw_windows:
        if merged and s - merged[-1][1] <= merge_gap_sec:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))

    return merged


def _read_wav_int16(wav_path: str) -> np.ndarray:
    with wave.open(wav_path, "rb") as wf:
        frames = wf.readframes(wf.getnframes())
    return np.frombuffer(frames, dtype=np.int16)


def _write_wav_int16(wav_path: str, samples: np.ndarray, sample_rate: int) -> None:
    with wave.open(wav_path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(samples.astype(np.int16).tobytes())


def _wav_to_mono_flac(wav_path: str, flac_path: str) -> None:
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            wav_path,
            "-ac",
            "1",
            "-ar",
            str(TARGET_SAMPLE_RATE),
            "-c:a",
            "flac",
            flac_path,
        ],
        capture_output=True,
        text=True,
        check=True,
    )
