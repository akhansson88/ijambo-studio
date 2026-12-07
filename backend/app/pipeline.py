from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import tempfile
from collections import defaultdict
from typing import Any, AsyncGenerator, Dict, List, Optional

from .config import get_settings
from .dubbing import generate_synced_dub_track, should_dub_cue
from .firebase_store import get_store, utc_plus_hours_iso
from .llm import recover_uncovered_speech_cues, run_two_pass_cleanup_and_translation
from .media import (
    download_google_drive_video,
    extract_mono_speech_audio,
    probe_media_duration,
)
from .models import JobStage, SermonJob, SpeechStats
from .srt import estimate_credits, segment_words_to_cues, serialize_srt, validate_srt
from .stt import transcribe_kinyarwanda_gcs

logger = logging.getLogger(__name__)


class JobEventBroker:
    """In-process pub/sub for live Server-Sent Events (SSE) job progress updates."""

    def __init__(self) -> None:
        self._subscribers: Dict[str, List[asyncio.Queue]] = defaultdict(list)

    def publish(self, job: SermonJob) -> None:
        payload = json.dumps(
            {
                "id": job.id,
                "stage": job.stage.value,
                "progress": job.progress,
                "status_message": job.status_message,
                "error": job.error,
                "cues_count": len(job.cues),
                "has_dub": bool(job.dub_audio_url),
            }
        )
        for q in list(self._subscribers.get(job.id, [])):
            try:
                q.put_nowait(payload)
            except asyncio.QueueFull:
                pass

    async def subscribe(self, job_id: str) -> AsyncGenerator[str, None]:
        q: asyncio.Queue = asyncio.Queue(maxsize=64)
        self._subscribers[job_id].append(q)
        try:
            store = get_store()
            current = store.get_job(job_id)
            if current:
                yield f"data: {json.dumps({'id': current.id, 'stage': current.stage.value, 'progress': current.progress, 'status_message': current.status_message, 'error': current.error, 'cues_count': len(current.cues), 'has_dub': bool(current.dub_audio_url)})}\n\n"
                if current.stage in (JobStage.ready, JobStage.failed):
                    return

            while True:
                try:
                    data = await asyncio.wait_for(q.get(), timeout=20.0)
                    yield f"data: {data}\n\n"
                    parsed = json.loads(data)
                    if parsed.get("stage") in ("ready", "failed"):
                        break
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
        finally:
            if q in self._subscribers.get(job_id, []):
                self._subscribers[job_id].remove(q)


broker = JobEventBroker()


def _update_job_progress(
    job: SermonJob, stage: JobStage, progress: int, message: str
) -> None:
    job.stage = stage
    job.progress = progress
    job.status_message = message
    get_store().save_job(job)
    broker.publish(job)


def run_sermon_pipeline_sync(
    job_id: str,
    local_video_path: Optional[str] = None,
    clip_start: Optional[float] = None,
    clip_end: Optional[float] = None,
) -> SermonJob:
    """
    Full synchronous processing pipeline executed in a background worker thread:
    1. Download (if Google Drive) or inspect uploaded video -> verify credit charge.
    2. Audio Prep: FFmpeg 16kHz Mono (-ac 1) + Music-Robust Conditioning + Silero VAD.
    3. Upload mono audio to GCS -> Google Cloud Speech-to-Text V2 BatchRecognize
       (multi-language rw-RW filter) -> mandatory auto-delete of staging GCS object.
    4. Cue segmentation (<=42 chars/line, 2 lines, 1.2s-6.5s, zero overlap, split on language change).
    5. Two-Pass LLM (Pass 1 strict RW/FR/EN speech filter & proofreading, Pass 2 English translation).
    6. Optional Ijambo Auto-Dub English voiceover stitched to exact timestamps (Kinyarwanda cues ONLY; French & English keep original voice).
    7. Upload final video, _rw.srt, _en.srt, and dub_en.mp3 to storage (24h auto-delete for user jobs, permanent demos/ prefix for showcase examples).
    """
    store = get_store()
    job = store.get_job(job_id)
    if not job:
        raise RuntimeError(f"Job {job_id} not found.")

    work_dir = tempfile.mkdtemp(prefix=f"ijambo_{job_id}_")
    charged_credits = job.credits_charged

    try:
        video_path = local_video_path
        if job.source_type == "google_drive" and not video_path:
            _update_job_progress(
                job,
                JobStage.audio_prep,
                6,
                "Importing video from Google Drive...",
            )
            video_path, drive_title = download_google_drive_video(
                job.source_url or "",
                work_dir,
                max_bytes=get_settings().max_upload_mb * 1024 * 1024,
                clip_start=clip_start,
                clip_end=clip_end,
            )
            if not job.title or job.title == "Google Drive Sermon":
                job.title = drive_title
                safe_stem = "".join(
                    c if c.isalnum() or c in ("-", "_") else "_" for c in drive_title[:60]
                ).strip("_") or "sermon"
                job.filename = f"{safe_stem}.mp4"

        if not video_path or not os.path.exists(video_path):
            raise RuntimeError("Video file is missing for processing.")

        # Measure duration and charge credits if not yet charged (e.g. Google Drive imports)
        duration = probe_media_duration(video_path)
        job.duration_seconds = round(duration, 2)
        if charged_credits <= 0:
            needed, _ = estimate_credits(
                duration, job.processing_mode.value, job.enable_dubbing
            )
            ok, remaining = store.adjust_credits(
                uid=job.uid,
                delta=-needed,
                reason="sermon_processing_job",
                meta={"job_id": job.id, "duration_seconds": duration},
            )
            if not ok:
                raise RuntimeError(
                    f"Insufficient credits: this video requires {needed} credits, "
                    f"but your balance is {remaining}. Please upgrade your plan."
                )
            job.credits_charged = needed
            charged_credits = needed

        # Stage 1: FFmpeg 16kHz Mono (-ac 1) + Music-Robust Silero VAD
        _update_job_progress(
            job,
            JobStage.audio_prep,
            14,
            "Extracting 16 kHz mono audio & removing background music/silence with Silero VAD...",
        )
        prepared = extract_mono_speech_audio(video_path, work_dir)

        # Stage 2: GCS Staging Upload + Google Cloud Speech-to-Text V2 (Kinyarwanda-only)
        _update_job_progress(
            job,
            JobStage.uploading_gcs,
            26,
            "Uploading 16 kHz mono audio to Cloud Storage staging...",
        )

        def _stt_progress(msg: str, pct: int) -> None:
            st = JobStage.uploading_gcs if pct < 35 else JobStage.transcribing
            _update_job_progress(job, st, pct, msg)

        stt_result = transcribe_kinyarwanda_gcs(
            prepared=prepared,
            job_id=job.id,
            mode=job.processing_mode,
            on_status=_stt_progress,
        )

        # Stage 3: Cue Segmentation (YouTube 42-char / 2-line / 1.2s-6.5s / zero-overlap rules)
        _update_job_progress(
            job,
            JobStage.cleaning_translating,
            56,
            "Grouping Kinyarwanda, French & English timestamps into YouTube-compliant subtitle cues...",
        )
        raw_cues = segment_words_to_cues(stt_result.words)

        # Stage 4: Two-Pass Cleanup & Translation (RW/FR/EN detected; music/singing removed)
        def _llm_progress(msg: str, pct: int) -> None:
            _update_job_progress(job, JobStage.cleaning_translating, pct, msg)

        final_cues, llm_dropped = run_two_pass_cleanup_and_translation(
            cues=raw_cues,
            glossary=job.glossary,
            on_status=_llm_progress,
        )

        # Stage 4b: Music-Robust Gap Recovery (recovers any VAD speech dropped by STT over church keyboard/reverb)
        final_cues, recovered_count = recover_uncovered_speech_cues(
            raw_mono_wav_path=prepared.raw_mono_wav_path,
            speech_segments=prepared.segments,
            existing_cues=final_cues,
            work_dir=work_dir,
            glossary=job.glossary,
            on_status=_llm_progress,
        )
        if recovered_count:
            logger.info(
                "Recovered %d additional Kinyarwanda cues over background music for job %s",
                recovered_count,
                job.id,
            )
        job.cues = final_cues

        # Stage 5: Optional Ijambo Auto-Dub
        dub_mp3_path: Optional[str] = None
        if job.enable_dubbing and final_cues:
            def _dub_progress(msg: str, pct: int) -> None:
                _update_job_progress(job, JobStage.generating_dub, pct, msg)

            _update_job_progress(
                job,
                JobStage.generating_dub,
                80,
                f"Synthesizing Ijambo Auto-Dub English voiceover ({job.dub_voice})...",
            )
            try:
                dub_mp3_path = generate_synced_dub_track(
                    cues=final_cues,
                    total_video_duration=duration,
                    work_dir=work_dir,
                    voice_name=job.dub_voice or "Charon",
                    on_status=_dub_progress,
                )
            except Exception as dub_err:
                logger.error("Ijambo Auto-Dub failed (subtitles preserved): %s", dub_err)

        # Stage 6: Serialize & Validate YouTube SRTs + Upload Artifacts (24h auto-delete for users, permanent for demos)
        _update_job_progress(
            job,
            JobStage.saving_firebase,
            93,
            "Validating YouTube .SRT files and preparing 24-hour download & YouTube upload package...",
        )
        srt_rw = serialize_srt(final_cues, track="rw")
        srt_en = serialize_srt(final_cues, track="en")

        ok_rw, errs_rw = validate_srt(srt_rw)
        ok_en, errs_en = validate_srt(srt_en)
        if not ok_rw or not ok_en:
            logger.warning("SRT validation warnings: rw=%s en=%s", errs_rw, errs_en)

        base_storage_prefix = (
            f"demos/{job.id}"
            if job.is_public_demo
            else f"users/{job.uid}/videos/{job.id}"
        )
        job.expires_at = (
            None
            if job.is_public_demo
            else utc_plus_hours_iso(get_settings().video_retention_hours)
        )
        video_storage_path = f"{base_storage_prefix}/source.mp4"
        job.video_storage_path = video_storage_path
        job.video_url = store.upload_media_file(
            video_path, video_storage_path, content_type="video/mp4"
        )
        job.srt_rw_url = store.upload_text_file(
            srt_rw, f"{base_storage_prefix}/subtitles_rw.srt"
        )
        job.srt_en_url = store.upload_text_file(
            srt_en, f"{base_storage_prefix}/subtitles_en.srt"
        )

        if dub_mp3_path and os.path.exists(dub_mp3_path):
            dub_storage_path = f"{base_storage_prefix}/dub_en.mp3"
            job.dub_storage_path = dub_storage_path
            job.dub_audio_url = store.upload_media_file(
                dub_mp3_path, dub_storage_path, content_type="audio/mpeg"
            )

        rw_kept = sum(
            1
            for c in final_cues
            if (c.detected_language or "rw-RW").lower().startswith(("rw", "rn", "kin"))
        )
        fr_kept = sum(
            1
            for c in final_cues
            if (c.detected_language or "").lower().startswith("fr")
        )
        en_kept = sum(
            1
            for c in final_cues
            if (c.detected_language or "").lower().startswith("en")
        )
        dubbed_count = (
            sum(1 for c in final_cues if should_dub_cue(c))
            if job.dub_audio_url
            else 0
        )

        job.stats = SpeechStats(
            total_video_seconds=round(duration, 2),
            speech_seconds_detected=prepared.speech_seconds,
            music_or_silence_trimmed_seconds=prepared.trimmed_seconds,
            non_kinyarwanda_segments_dropped=stt_result.dropped_non_rw_segments + llm_dropped,
            kinyarwanda_cues_kept=rw_kept,
            french_cues_kept=fr_kept,
            english_cues_kept=en_kept,
            dubbed_cues_count=dubbed_count,
            estimated_stt_cost_usd=stt_result.estimated_cost_usd,
        )

        lang_bits = [f"{rw_kept} Kinyarwanda"]
        if fr_kept:
            lang_bits.append(f"{fr_kept} French")
        if en_kept:
            lang_bits.append(f"{en_kept} English")

        _update_job_progress(
            job,
            JobStage.ready,
            100,
            f"Ready: {len(final_cues)} cues ({', '.join(lang_bits)})"
            + (
                f" with Ijambo Auto-Dub ({dubbed_count} RW cues dubbed; FR/EN kept original)."
                if job.dub_audio_url
                else "."
            ),
        )
        return job

    except Exception as exc:
        logger.exception("Pipeline failed for job %s", job_id)
        # Refund credits automatically when a job fails so members never lose paid credits
        if charged_credits > 0:
            store.adjust_credits(
                uid=job.uid,
                delta=charged_credits,
                reason="job_failed_auto_refund",
                meta={"job_id": job.id, "error": str(exc)[:200]},
            )
            job.credits_charged = 0

        job.error = str(exc)
        _update_job_progress(job, JobStage.failed, 100, f"Processing failed: {exc}")
        return job
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)
        if local_video_path and os.path.exists(local_video_path):
            try:
                os.remove(local_video_path)
            except OSError:
                pass
