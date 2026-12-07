from __future__ import annotations

import json
import logging
import os
import subprocess
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple

import numpy as np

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


def download_youtube_video(
    youtube_url: str,
    out_dir: str,
    clip_start: Optional[float] = None,
    clip_end: Optional[float] = None,
) -> Tuple[str, str]:
    """
    Download a YouTube video (max 480p mp4 for fast processing and playback)
    and optionally trim to [clip_start, clip_end].
    Returns (video_path, video_title).
    """
    Path(out_dir).mkdir(parents=True, exist_ok=True)

    # Try multiple YouTube player client strategies (Cloud Run IPs often succeed on android_vr/tv_embedded
    # even when web client asks for bot verification).
    strategies = [
        ["--extractor-args", "youtube:player_client=android_vr"],
        ["--extractor-args", "youtube:player_client=tv_embedded"],
        ["--js-runtimes", "node", "--remote-components", "ejs:github"],
        ["--extractor-args", "youtube:player_client=ios"],
    ]

    title = "Sermon Video"
    chosen_args: List[str] = strategies[0]
    last_err = ""
    for extra in strategies:
        meta_cmd = ["yt-dlp", *extra, "--dump-json", "--no-download", youtube_url]
        meta_proc = subprocess.run(meta_cmd, capture_output=True, text=True)
        if meta_proc.returncode == 0 and meta_proc.stdout.strip():
            try:
                meta = json.loads(meta_proc.stdout.splitlines()[0])
                title = meta.get("title") or title
                chosen_args = extra
                break
            except Exception:
                pass
        last_err = (meta_proc.stderr or meta_proc.stdout or "").strip()[-300:]
        logger.warning("yt-dlp probe failed with %s: %s", extra, last_err)

    raw_path = os.path.join(out_dir, "youtube_source.mp4")
    dl_ok = False
    for extra in [chosen_args] + [s for s in strategies if s != chosen_args]:
        if os.path.exists(raw_path):
            try:
                os.remove(raw_path)
            except OSError:
                pass
        dl_cmd = [
            "yt-dlp",
            *extra,
            "-f",
            "134+140/bestvideo[height<=480][ext=mp4]+bestaudio[ext=m4a]/best[height<=480][ext=mp4]/best",
            "--merge-output-format",
            "mp4",
            "-o",
            raw_path,
            youtube_url,
        ]
        dl_proc = subprocess.run(dl_cmd, capture_output=True, text=True)
        if dl_proc.returncode == 0 and os.path.exists(raw_path) and os.path.getsize(raw_path) > 10_000:
            dl_ok = True
            break
        last_err = (dl_proc.stderr or dl_proc.stdout or "").strip()[-300:]
        logger.warning("yt-dlp download failed with %s: %s", extra, last_err)

    if not dl_ok:
        raise RuntimeError(
            "YouTube blocked automated server download for this link. "
            "Please download the MP4 to your device and use 'Upload Video File' instead. "
            f"(Details: {last_err[:180]})"
        )

    if clip_start is not None or clip_end is not None:
        clipped_path = os.path.join(out_dir, "youtube_clipped.mp4")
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
