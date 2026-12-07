from __future__ import annotations

import logging
import os
import uuid
from dataclasses import dataclass
from typing import Callable, List, Optional, Tuple

from google.api_core.client_options import ClientOptions
from google.api_core.exceptions import GoogleAPICallError, InvalidArgument
from google.cloud import storage
from google.cloud.speech_v2 import SpeechClient
from google.cloud.speech_v2.types import cloud_speech

from .config import get_settings
from .media import PreparedAudio, map_compact_time_to_original
from .models import ProcessingMode
from .srt import TimedWord

logger = logging.getLogger(__name__)

# Secondary church languages configured for multi-language auto-detection
# so English, French, and Swahili speech can be programmatically identified and excluded.
KINYARWANDA_CODE = "rw-RW"
SECONDARY_CHURCH_LANGUAGES = ["en-US", "fr-FR"]


@dataclass
class STTResult:
    words: List[TimedWord]
    dropped_non_rw_segments: int
    total_segments: int
    model_used: str
    estimated_cost_usd: float


def is_kinyarwanda_code(code: Optional[str]) -> bool:
    if not code:
        return True  # single-language rw-RW response may omit language_code
    normalized = code.strip().lower()
    return normalized in ("rw", "rw-rw", "kin", "rn", "rn-bi")


def normalize_supported_language(code: Optional[str]) -> Optional[str]:
    """
    Normalize detected STT language codes for our 3 supported church subtitle languages:
    - Kinyarwanda / Kirundi -> "rw-RW" (subtitled + translated + eligible for Ijambo Auto-Dub)
    - French -> "fr-FR" (subtitled + translated to EN, NEVER auto-dubbed)
    - English -> "en-US" (subtitled cleanly, NEVER auto-dubbed)
    Returns None for unsupported languages (dropped).
    """
    if not code:
        return "rw-RW"
    norm = code.strip().lower()
    if norm in ("rw", "rw-rw", "kin", "rn", "rn-bi"):
        return "rw-RW"
    if norm == "fr" or norm.startswith("fr-"):
        return "fr-FR"
    if norm == "en" or norm.startswith("en-"):
        return "en-US"
    return None


def transcribe_kinyarwanda_gcs(
    prepared: PreparedAudio,
    job_id: str,
    mode: ProcessingMode = ProcessingMode.standard,
    on_status: Optional[Callable[[str, int], None]] = None,
) -> STTResult:
    """
    Stage 2: Kinyarwanda-Only Transcription via Google Cloud Speech-to-Text V2 BatchRecognize.
    - Uploads the 16kHz mono FLAC to the configured GCS staging bucket.
    - Calls BatchRecognize with word time offsets enabled (Standard or Dynamic Batch).
    - Configures multi-language detection (rw-RW + en-US, fr-FR, sw-KE) and programmatically
      drops every segment whose detected language code is not rw-RW.
    - ALWAYS deletes the temporary GCS staging object in a finally block (billing protection).
    """
    settings = get_settings()
    if not settings.gcp_project_id:
        raise RuntimeError("GCP_PROJECT_ID is not configured.")
    bucket_name = settings.gcs_staging_bucket or settings.firebase_storage_bucket
    if not bucket_name:
        raise RuntimeError("GCS_staging_bucket or FIREBASE_STORAGE_BUCKET is not configured.")

    storage_client = storage.Client(project=settings.gcp_project_id)
    bucket = storage_client.bucket(bucket_name)
    blob_name = f"staging/{job_id}/{uuid.uuid4().hex[:8]}_mono_16k.flac"
    blob = bucket.blob(blob_name)
    gcs_uri = f"gs://{bucket_name}/{blob_name}"

    if on_status:
        on_status("Uploading 16 kHz mono audio to Cloud Storage staging...", 28)

    blob.upload_from_filename(prepared.upload_audio_path, content_type="audio/flac")
    logger.info("Uploaded mono staging audio to %s", gcs_uri)

    try:
        if on_status:
            mode_label = (
                "Dynamic Batch (Economy)"
                if mode == ProcessingMode.dynamic_batch
                else "Standard (Fast)"
            )
            on_status(
                f"Transcribing Kinyarwanda speech ({mode_label})...",
                42,
            )

        location = settings.gcp_location or "us-central1"
        api_endpoint = (
            f"{location}-speech.googleapis.com"
            if location != "global"
            else "speech.googleapis.com"
        )
        speech_client = SpeechClient(
            client_options=ClientOptions(api_endpoint=api_endpoint)
        )
        recognizer = (
            f"projects/{settings.gcp_project_id}/locations/{location}/recognizers/_"
        )

        # Try primary model (chirp_2 / long) with multi-language filtering;
        # gracefully fall back if a region/model rejects multi-language or dynamic batching.
        response, model_used = _execute_batch_recognize_with_fallback(
            speech_client=speech_client,
            recognizer=recognizer,
            gcs_uri=gcs_uri,
            mode=mode,
            primary_model=settings.stt_model,
            fallback_model=settings.stt_fallback_model,
        )

        words, dropped_count, total_segments = _extract_rw_words(
            response=response,
            gcs_uri=gcs_uri,
            segments=prepared.segments,
        )

        rate = (
            settings.dynamic_stt_rate_usd_per_min
            if mode == ProcessingMode.dynamic_batch
            else settings.standard_stt_rate_usd_per_min
        )
        billed_minutes = max(0.25, prepared.speech_seconds / 60.0)
        estimated_cost = round(billed_minutes * rate, 4)

        return STTResult(
            words=words,
            dropped_non_rw_segments=dropped_count,
            total_segments=total_segments,
            model_used=model_used,
            estimated_cost_usd=estimated_cost,
        )
    finally:
        # Mandatory billing protection: always remove temporary staging audio from GCS
        try:
            if blob.exists():
                blob.delete()
                logger.info("Deleted temporary GCS staging audio %s", gcs_uri)
        except Exception as cleanup_err:
            logger.error(
                "Failed to delete temporary GCS object %s: %s", gcs_uri, cleanup_err
            )


def _execute_batch_recognize_with_fallback(
    speech_client: SpeechClient,
    recognizer: str,
    gcs_uri: str,
    mode: ProcessingMode,
    primary_model: str,
    fallback_model: str,
) -> Tuple[cloud_speech.BatchRecognizeResponse, str]:
    """
    Attempt BatchRecognize with multi-language rw-RW + secondary church languages.
    If the selected model/region rejects multi-language or word offsets, retry cleanly
    with single-language rw-RW (where LLM Pass 1 + language verification filters non-Kinyarwanda).
    """
    attempts = [
        (primary_model, [KINYARWANDA_CODE] + SECONDARY_CHURCH_LANGUAGES, True),
        (primary_model, [KINYARWANDA_CODE], True),
        (fallback_model, [KINYARWANDA_CODE] + SECONDARY_CHURCH_LANGUAGES, True),
        (fallback_model, [KINYARWANDA_CODE], True),
        (primary_model, [KINYARWANDA_CODE], False),
    ]

    last_err: Optional[Exception] = None
    seen = set()
    for model_name, lang_codes, enable_word_offsets in attempts:
        key = (model_name, tuple(lang_codes), enable_word_offsets)
        if not model_name or key in seen:
            continue
        seen.add(key)
        try:
            config = cloud_speech.RecognitionConfig(
                auto_decoding_config=cloud_speech.AutoDetectDecodingConfig(),
                language_codes=lang_codes,
                model=model_name,
                features=cloud_speech.RecognitionFeatures(
                    enable_automatic_punctuation=False,
                    enable_word_time_offsets=enable_word_offsets,
                    enable_word_confidence=False,
                ),
            )
            req_kwargs = {
                "recognizer": recognizer,
                "config": config,
                "files": [cloud_speech.BatchRecognizeFileMetadata(uri=gcs_uri)],
                "recognition_output_config": cloud_speech.RecognitionOutputConfig(
                    inline_response_config=cloud_speech.InlineOutputConfig()
                ),
            }
            if mode == ProcessingMode.dynamic_batch:
                req_kwargs["processing_strategy"] = (
                    cloud_speech.BatchRecognizeRequest.ProcessingStrategy.DYNAMIC_BATCHING
                )

            request = cloud_speech.BatchRecognizeRequest(**req_kwargs)
            operation = speech_client.batch_recognize(request=request)
            timeout = 1800 if mode == ProcessingMode.standard else 7200
            response = operation.result(timeout=timeout)
            # Check inline file_result error too (e.g. multi-language rw-RW internal error)
            fr = response.results.get(gcs_uri) or (
                next(iter(response.results.values())) if response.results else None
            )
            if fr and fr.error and fr.error.message:
                raise GoogleAPICallError(f"Inline file error: {fr.error.message}")
            logger.info(
                "STT V2 BatchRecognize succeeded with model=%s langs=%s word_offsets=%s",
                model_name,
                lang_codes,
                enable_word_offsets,
            )
            return response, model_name
        except (InvalidArgument, GoogleAPICallError) as err:
            logger.warning(
                "STT V2 attempt failed (model=%s langs=%s word_offsets=%s): %s",
                model_name,
                lang_codes,
                enable_word_offsets,
                err,
            )
            last_err = err

    raise RuntimeError(f"Google Cloud Speech-to-Text V2 failed: {last_err}")


def _duration_to_seconds(dur) -> float:
    if dur is None:
        return 0.0
    if hasattr(dur, "total_seconds"):
        return float(dur.total_seconds())
    secs = getattr(dur, "seconds", 0) or 0
    nanos = getattr(dur, "nanos", 0) or 0
    return float(secs) + float(nanos) / 1e9


def _extract_rw_words(
    response: cloud_speech.BatchRecognizeResponse,
    gcs_uri: str,
    segments,
) -> Tuple[List[TimedWord], int, int]:
    """
    Parse BatchRecognize inline results, programmatically drop non-rw-RW segments,
    and map word timestamps from VAD-compacted audio back to exact original video timestamps.
    """
    file_result = response.results.get(gcs_uri)
    if file_result is None and response.results:
        file_result = next(iter(response.results.values()))
    if file_result is None:
        return [], 0, 0

    if file_result.error and file_result.error.message:
        raise RuntimeError(f"STT V2 file error: {file_result.error.message}")

    transcript = file_result.transcript
    if not transcript or not transcript.results:
        return [], 0, 0

    kept_words: List[TimedWord] = []
    dropped_segments = 0
    total_segments = 0
    prev_end_compact = 0.0

    for res in transcript.results:
        if not res.alternatives:
            continue
        total_segments += 1

        detected_lang = getattr(res, "language_code", "") or ""
        canonical_lang = normalize_supported_language(detected_lang)
        if not canonical_lang:
            dropped_segments += 1
            logger.debug("Dropped unsupported language segment (lang=%s)", detected_lang)
            continue

        alt = res.alternatives[0]
        seg_end_compact = _duration_to_seconds(getattr(res, "result_end_offset", None))

        if alt.words:
            for w in alt.words:
                w_text = (w.word or "").strip()
                if not w_text:
                    continue
                c_start = _duration_to_seconds(w.start_offset)
                c_end = _duration_to_seconds(w.end_offset)
                if c_end <= c_start:
                    c_end = c_start + 0.15
                orig_start = map_compact_time_to_original(c_start, segments)
                orig_end = map_compact_time_to_original(c_end, segments)
                if orig_end <= orig_start:
                    orig_end = round(orig_start + max(0.12, c_end - c_start), 3)
                kept_words.append(
                    TimedWord(
                        word=w_text,
                        start=orig_start,
                        end=orig_end,
                        language_code=canonical_lang,
                        confidence=float(getattr(w, "confidence", 0.0) or alt.confidence or 0.9),
                    )
                )
        else:
            # Fallback if model returned segment text without word offsets:
            # distribute timestamps proportionally across the segment duration.
            tokens = [t for t in (alt.transcript or "").strip().split() if t]
            if tokens:
                c_start = prev_end_compact
                c_end = max(seg_end_compact, c_start + max(1.2, len(tokens) * 0.35))
                span = c_end - c_start
                step = span / len(tokens)
                for idx, tok in enumerate(tokens):
                    ws = c_start + idx * step
                    we = ws + step
                    orig_s = map_compact_time_to_original(ws, segments)
                    orig_e = map_compact_time_to_original(we, segments)
                    if orig_e <= orig_s:
                        orig_e = round(orig_s + step, 3)
                    kept_words.append(
                        TimedWord(
                            word=tok,
                            start=orig_s,
                            end=orig_e,
                            language_code=canonical_lang,
                            confidence=float(alt.confidence or 0.85),
                        )
                    )

        if seg_end_compact > prev_end_compact:
            prev_end_compact = seg_end_compact

    return kept_words, dropped_segments, total_segments
