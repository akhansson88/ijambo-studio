from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from google import genai
from google.genai import types

from .config import get_settings
from .media import SpeechSegment
from .models import SubtitleCue
from .srt import normalize_cue_timings, wrap_caption_lines

logger = logging.getLogger(__name__)

BIBLICAL_KINYARWANDA_TERMS = [
    "Yesu Kristo",
    "Bibiliya",
    "Zaburi",
    "Umwuka Wera",
    "Imana",
    "Uwiteka",
    "Ubutumwa Bwiza",
    "Itorero",
    "Umwami",
    "Abefeso",
    "Abaroma",
    "Yohana",
    "Matayo",
    "Mariko",
    "Luka",
    "Ibyakozwe n'Intumwa",
    "Ibyahishuwe",
]


def _get_gemini_client() -> genai.Client:
    settings = get_settings()
    if settings.use_vertex_ai and settings.gcp_project_id:
        return genai.Client(
            vertexai=True,
            project=settings.gcp_project_id,
            location=settings.vertex_location or "us-central1",
        )
    if not settings.gemini_api_key:
        raise RuntimeError("GEMINI_API_KEY or Vertex AI GCP_PROJECT_ID is not configured.")
    return genai.Client(api_key=settings.gemini_api_key)


def _call_llm_json(system_prompt: str, user_payload: str) -> dict:
    """Call configured LLM provider (Gemini default, OpenAI optional) and return parsed JSON."""
    settings = get_settings()

    if settings.llm_provider.lower() == "openai" and settings.openai_api_key:
        from openai import OpenAI

        client = OpenAI(api_key=settings.openai_api_key)
        resp = client.chat.completions.create(
            model=settings.openai_text_model,
            response_format={"type": "json_object"},
            temperature=0.1,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_payload},
            ],
        )
        return json.loads(resp.choices[0].message.content or "{}")

    client = _get_gemini_client()
    cfg_kwargs = {
        "system_instruction": system_prompt,
        "temperature": 0.1,
        "response_mime_type": "application/json",
        "max_output_tokens": 8192,
    }
    try:
        cfg_kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=0)
    except Exception:
        pass
    response = client.models.generate_content(
        model=settings.gemini_text_model,
        contents=user_payload,
        config=types.GenerateContentConfig(**cfg_kwargs),
    )
    text = (response.text or "").strip()
    if not text:
        return {}
    # Strip markdown fences if model ever includes them
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.MULTILINE).strip()
    parsed = json.loads(text)
    if isinstance(parsed, list):
        return {"cues": parsed}
    return parsed if isinstance(parsed, dict) else {}


def run_two_pass_cleanup_and_translation(
    cues: List[SubtitleCue],
    glossary: Optional[List[str]] = None,
    on_status: Optional[Callable[[str, int], None]] = None,
    batch_size: int = 20,
) -> Tuple[List[SubtitleCue], int]:
    """
    Stage 4: Two-Pass LLM Pipeline.
    - Pass 1 (Kinyarwanda Proofreading & Strict Language Gate):
      Restores punctuation, capitalization, Kinyarwanda apostrophes (e.g., n'abagabo, ry'Imana),
      and biblical terminology (Yesu Kristo, Bibiliya, Zaburi, Umwuka Wera).
      STRICTLY DELETES any non-Kinyarwanda speech (English, French, Swahili, etc.), singing/music
      hallucinations, or phonetic gibberish rather than translating them into Kinyarwanda.
    - Pass 2 (English Sermon Translation):
      Translates ONLY verified Kinyarwanda cues into clear, natural sermon English with 1:1
      timestamp alignment and <= 42 chars/line, max 2 lines per cue.
    Returns (verified_and_translated_cues, dropped_non_rw_cues_count).
    """
    if not cues:
        return [], 0

    glossary_terms = list(dict.fromkeys(BIBLICAL_KINYARWANDA_TERMS + (glossary or [])))
    glossary_str = ", ".join(glossary_terms)

    # --- PASS 1: Multilingual Speech Verification (RW / FR / EN) & Proofreading ---
    if on_status:
        on_status("Pass 1/2: Detecting Kinyarwanda, French & English speech and proofreading...", 62)

    pass1_system = f"""You are a senior native Kinyarwanda / Kirundi / Kinyamulenge, French, and English sermon editor and language classifier.
Your job is Pass 1: proofread raw Speech-to-Text subtitle cues, classify the ACTUAL spoken language of each cue as "rw-RW", "fr-FR", or "en-US", and REMOVE ONLY music/singing hallucinations, gibberish, or unsupported languages.

STRICT RULES:
1. SUPPORTED SPOKEN LANGUAGES (keep all three!):
   - "rw-RW": spoken Kinyarwanda, Kirundi, or Kinyamulenge.
   - "fr-FR": spoken French (even a single French sentence or Bible verse).
   - "en-US": spoken English (even a single English sentence or greeting).
2. NEVER translate French or English into Kinyarwanda, and NEVER translate Kinyarwanda into French/English in Pass 1. Proofread each kept cue in the EXACT language the speaker spoke!
3. If a cue is phonetic gibberish, background worship music/choir singing lyrics hallucinated by ASR, clapping, or an unsupported language (e.g. Swahili/Lingala), set "keep": false and "text": "".
4. Accurate language tagging is CRITICAL because Ijambo Auto-Dub ONLY dubs "rw-RW" cues and NEVER dubs "fr-FR" or "en-US" cues!
   - If the entire cue (or almost all of it) is spoken in French, tag "lang": "fr-FR".
   - If the entire cue (or almost all of it) is spoken in English, tag "lang": "en-US".
   - If the cue is spoken in Kinyarwanda/Kirundi/Kinyamulenge (even if it contains a proper name like "Nkunda Gospel" or "Refresh Europe"), tag "lang": "rw-RW".
5. For kept cues:
   - Restore natural punctuation, capitalization, Kinyarwanda apostrophes (n'abagabo, ry'Imana, y'Imana, k'Uwiteka, mu izina rya Yesu), French accents, and biblical terminology: {glossary_str}.
   - Keep text concise and faithful to what the speaker said (max 84 characters per cue).
6. Preserve every cue "id" exactly. Do not invent new cues or change cue IDs.

Return JSON with this exact schema:
{{
  "cues": [
    {{"id": "string", "keep": true, "lang": "rw-RW", "text": "cleaned text in original spoken language"}}
  ]
}}"""

    kept_cues: List[SubtitleCue] = []
    dropped_count = 0

    def _canonical_lang(raw_lang: Optional[str], fallback: str = "rw-RW") -> str:
        norm = (raw_lang or "").strip().lower()
        if norm in ("fr", "fr-fr", "french"):
            return "fr-FR"
        if norm in ("en", "en-us", "en-gb", "english"):
            return "en-US"
        if norm in ("rw", "rw-rw", "kin", "rn", "rn-bi", "kinyarwanda", "kirundi"):
            return "rw-RW"
        return fallback

    for start_idx in range(0, len(cues), batch_size):
        batch = cues[start_idx : start_idx + batch_size]
        payload = json.dumps(
            {
                "cues": [
                    {
                        "id": c.id,
                        "start": c.start,
                        "end": c.end,
                        "hint_lang": c.detected_language,
                        "raw_text": c.rw.replace("\n", " "),
                    }
                    for c in batch
                ]
            },
            ensure_ascii=False,
        )
        result = _call_llm_json(pass1_system, payload)
        decisions: Dict[str, dict] = {
            str(item.get("id")): item for item in (result.get("cues") or [])
        }

        for cue in batch:
            dec = decisions.get(cue.id)
            if not dec:
                if cue.rw.strip():
                    kept_cues.append(cue)
                else:
                    dropped_count += 1
                continue

            keep = bool(dec.get("keep", False))
            cleaned = (dec.get("text") or dec.get("rw") or "").strip()
            if not keep or not cleaned:
                dropped_count += 1
                continue

            updated = cue.model_copy(deep=True)
            updated.detected_language = _canonical_lang(dec.get("lang"), cue.detected_language or "rw-RW")
            updated.rw = wrap_caption_lines(cleaned)
            kept_cues.append(updated)

    if not kept_cues:
        return [], dropped_count

    # --- PASS 2: Natural Sermon English Translation (1:1 Alignment) ---
    if on_status:
        on_status("Pass 2/2: Translating Kinyarwanda & French captions into English...", 74)

    pass2_system = f"""You are an expert trilingual Kinyarwanda/French-to-English Christian sermon translator for YouTube captions and voiceover.
Produce the clean English subtitle track ("en") for every cue with strict 1-to-1 alignment.

STRICT RULES:
1. Maintain strict 1-to-1 alignment with every cue ID and timestamp. Never merge, split, or drop cues.
2. If a cue has lang "rw-RW" or "fr-FR": translate it into clear, natural, reverent sermon English.
3. If a cue has lang "en-US": keep the speaker's English intact (only light punctuation/casing cleanup).
4. Respect YouTube readability: aim for at most 42 characters per line and at most 2 lines (<= 84 characters total per cue) while preserving the full spiritual meaning.
5. Use surrounding cues in the batch for sentence flow and accurate pronouns, verb tense, and biblical phrasing.
6. Keep names of pastors, churches, and Scripture references accurate: {glossary_str}.

Return JSON with this exact schema:
{{
  "cues": [
    {{"id": "string", "en": "English subtitle text"}}
  ]
}}"""

    translated_cues: List[SubtitleCue] = []
    for start_idx in range(0, len(kept_cues), batch_size):
        batch = kept_cues[start_idx : start_idx + batch_size]
        payload = json.dumps(
            {
                "cues": [
                    {
                        "id": c.id,
                        "start": c.start,
                        "end": c.end,
                        "lang": c.detected_language,
                        "text": c.rw.replace("\n", " "),
                    }
                    for c in batch
                ]
            },
            ensure_ascii=False,
        )
        result = _call_llm_json(pass2_system, payload)
        translations: Dict[str, str] = {
            str(item.get("id")): (item.get("en") or "").strip()
            for item in (result.get("cues") or [])
        }

        for cue in batch:
            en_text = translations.get(cue.id, "").strip()
            if not en_text and cue.detected_language == "en-US":
                en_text = cue.rw
            updated = cue.model_copy(deep=True)
            updated.en = wrap_caption_lines(en_text) if en_text else ""
            translated_cues.append(updated)

    normalized = normalize_cue_timings(translated_cues)
    return normalized, dropped_count


def retranslate_single_cue(
    rw_text: str,
    glossary: Optional[List[str]] = None,
    context_prev: str = "",
    context_next: str = "",
) -> str:
    """Re-translate a single edited Kinyarwanda cue into natural YouTube-ready English."""
    glossary_terms = list(dict.fromkeys(BIBLICAL_KINYARWANDA_TERMS + (glossary or [])))
    system_prompt = f"""You are a Kinyarwanda-to-English Christian sermon subtitle translator.
Translate the given Kinyarwanda cue into natural, accurate sermon English (<= 84 characters total for clean 2-line YouTube captions).
Glossary terms: {', '.join(glossary_terms)}.
Return JSON: {{"en": "translated English text"}}"""

    payload = json.dumps(
        {
            "previous_cue_rw": context_prev,
            "current_cue_rw": rw_text,
            "next_cue_rw": context_next,
        },
        ensure_ascii=False,
    )
    data = _call_llm_json(system_prompt, payload)
    en_text = (data.get("en") or "").strip()
    return wrap_caption_lines(en_text)


def compute_uncovered_speech_gaps(
    speech_segments: Sequence[SpeechSegment],
    existing_cues: Sequence[SubtitleCue],
    min_gap_sec: float = 3.0,
    coverage_pad_sec: float = 1.0,
) -> List[Tuple[float, float]]:
    """
    Identify speech intervals detected by VAD where Speech-to-Text V2 returned
    no subtitles (common when a preacher speaks over soft church piano/keyboard,
    worship pads, hall reverb, or congregation cheers).
    Returns sorted list of (gap_start, gap_end) in original video seconds.
    """
    if not speech_segments:
        return []

    # Merge nearby VAD segments into continuous speech spans
    spans: List[List[float]] = []
    for seg in sorted(speech_segments, key=lambda s: (s.orig_start, s.orig_end)):
        s, e = float(seg.orig_start), float(seg.orig_end)
        if e <= s:
            continue
        if spans and s - spans[-1][1] <= 2.0:
            spans[-1][1] = max(spans[-1][1], e)
        else:
            spans.append([s, e])

    # Subtract already-covered cue intervals
    covered = sorted(
        (max(0.0, float(c.start) - coverage_pad_sec), float(c.end) + coverage_pad_sec)
        for c in existing_cues
        if (c.rw or "").strip()
    )

    uncovered: List[Tuple[float, float]] = []
    for span_s, span_e in spans:
        remaining = [(span_s, span_e)]
        for cov_s, cov_e in covered:
            next_rem: List[Tuple[float, float]] = []
            for rs, re_ in remaining:
                if cov_e <= rs or cov_s >= re_:
                    next_rem.append((rs, re_))
                else:
                    if cov_s > rs:
                        next_rem.append((rs, cov_s))
                    if cov_e < re_:
                        next_rem.append((cov_e, re_))
            remaining = next_rem
            if not remaining:
                break
        for rs, re_ in remaining:
            if (re_ - rs) >= min_gap_sec:
                uncovered.append((round(rs, 3), round(re_, 3)))

    return uncovered


def recover_uncovered_speech_cues(
    raw_mono_wav_path: str,
    speech_segments: Sequence[SpeechSegment],
    existing_cues: Sequence[SubtitleCue],
    work_dir: str,
    glossary: Optional[List[str]] = None,
    chunk_sec: float = 30.0,
    on_status: Optional[Callable[[str, int], None]] = None,
) -> Tuple[List[SubtitleCue], int]:
    """
    Hybrid Music-Robust Recovery Pass:
    Whenever Google Cloud Speech-to-Text V2 drops speech due to church keyboard/music pads,
    clapping, or hall reverb, slice every uncovered VAD speech gap into tight 30-second
    chunks and run multimodal Kinyarwanda-only transcription + natural English translation
    anchored directly to the original audio timeline.
    Returns (merged_and_normalized_cues, recovered_cue_count).
    """
    gaps = compute_uncovered_speech_gaps(speech_segments, existing_cues)
    if not gaps or not raw_mono_wav_path or not os.path.exists(raw_mono_wav_path):
        return normalize_cue_timings(existing_cues), 0

    settings = get_settings()
    if settings.llm_provider.lower() == "openai" and not (
        settings.use_vertex_ai and settings.gcp_project_id
    ):
        # Multimodal audio recovery requires Vertex AI / Gemini audio input
        return normalize_cue_timings(existing_cues), 0

    # Split uncovered gaps into <= 30s chunks for tight timestamp accuracy (< 0.5s drift)
    chunks: List[Tuple[float, float]] = []
    for gs, ge in gaps:
        cursor = gs
        while cursor < ge - 1.0:
            cend = min(ge, cursor + chunk_sec)
            # Avoid tiny tail chunk < 6s by extending previous chunk slightly if possible
            if (ge - cend) < 6.0 and (ge - cursor) <= chunk_sec + 6.0:
                cend = ge
            chunks.append((round(cursor, 3), round(cend, 3)))
            cursor = cend

    if not chunks:
        return normalize_cue_timings(existing_cues), 0

    if on_status:
        on_status(
            f"Recovering Kinyarwanda speech over background music ({len(chunks)} segments)...",
            68,
        )

    glossary_terms = list(dict.fromkeys(BIBLICAL_KINYARWANDA_TERMS + (glossary or [])))
    glossary_str = ", ".join(glossary_terms)

    sys_prompt = f"""You are a senior native Kinyarwanda / Kirundi / Kinyamulenge, French, and English sermon transcriptionist and translator.
Listen carefully to the ENTIRE audio clip and transcribe ALL spoken Kinyarwanda (or Kirundi/Kinyamulenge), French, and English into YouTube-compliant subtitle cues with accurate timestamps relative to the start of THIS clip (0.0 to clip_duration).

STRICT RULES:
1. Capture EVERY spoken sentence in Kinyarwanda ("rw-RW"), French ("fr-FR"), or English ("en-US") from start to finish — even when soft church piano/keyboard, worship pads, reverb, or congregation cheers are playing underneath.
2. STRICTLY EXCLUDE pure instrumental music, applause-only stretches, or choir singing/worship songs without spoken preaching/dialogue.
3. Accurately tag each cue's "lang":
   - "rw-RW" for spoken Kinyarwanda/Kirundi/Kinyamulenge
   - "fr-FR" for spoken French (put French in "text", English translation in "en")
   - "en-US" for spoken English (put English in both "text" and "en")
   If a speaker switches between Kinyarwanda and French or English, split into separate cues so each cue has ONE clear "lang" tag (Ijambo Auto-Dub only dubs "rw-RW" cues and leaves "fr-FR"/"en-US" original voices untouched).
4. Timestamps MUST match when the speaker actually starts and finishes each phrase in this clip (0.0 <= start < end <= clip_duration). Never overlap cues.
5. Keep each cue YouTube-readable: 1.2s to 6.5s duration, concise phrasing (<= 84 characters per cue in both "text" and "en").
6. Restore clean Kinyarwanda spelling/apostrophes (n'abagabo, y'Imana, ry'Imana), French accents, and biblical terms: {glossary_str}.
7. If there is NO genuine spoken speech in this clip (only singing, music, or silence), return {{"cues": []}}.

Return ONLY valid JSON:
{{"cues": [{{"start": 0.5, "end": 4.2, "lang": "rw-RW", "text": "...", "en": "..."}}]}}"""

    chunk_dir = os.path.join(work_dir, "recovery_chunks")
    Path(chunk_dir).mkdir(parents=True, exist_ok=True)

    def _process_chunk(idx: int, c_start: float, c_end: float) -> List[SubtitleCue]:
        dur = max(0.5, c_end - c_start)
        mp3_path = os.path.join(chunk_dir, f"gap_{idx:04d}.mp3")
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-ss",
                f"{c_start:.3f}",
                "-i",
                raw_mono_wav_path,
                "-t",
                f"{dur:.3f}",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-b:a",
                "48k",
                mp3_path,
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        audio_bytes = Path(mp3_path).read_bytes()
        try:
            os.remove(mp3_path)
        except OSError:
            pass

        client = _get_gemini_client()
        cfg_kwargs = {
            "system_instruction": sys_prompt,
            "temperature": 0.1,
            "response_mime_type": "application/json",
            "max_output_tokens": 8192,
        }
        try:
            cfg_kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=0)
        except Exception:
            pass

        resp = client.models.generate_content(
            model=settings.gemini_text_model,
            contents=[
                types.Part.from_bytes(data=audio_bytes, mime_type="audio/mpeg"),
                (
                    f"Clip duration: {dur:.2f} seconds. Glossary: {glossary_str}. "
                    f"Transcribe all spoken Kinyarwanda (rw-RW), French (fr-FR), and English (en-US) "
                    f"speech in this {dur:.2f}s clip with exact timestamps (0.0 to {dur:.2f}), "
                    f"accurate 'lang' tag per cue, and natural English translations."
                ),
            ],
            config=types.GenerateContentConfig(**cfg_kwargs),
        )
        raw_text = (resp.text or "").strip()
        if not raw_text:
            return []
        raw_text = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text, flags=re.MULTILINE).strip()
        parsed = json.loads(raw_text)
        raw_items = parsed if isinstance(parsed, list) else (parsed.get("cues") or [])
        out: List[SubtitleCue] = []
        for item in raw_items:
            if not isinstance(item, dict):
                continue
            rw = (item.get("text") or item.get("rw") or "").strip()
            en = (item.get("en") or "").strip()
            raw_lang = (item.get("lang") or "rw-RW").strip().lower()
            if raw_lang.startswith("fr"):
                canon_lang = "fr-FR"
            elif raw_lang.startswith("en"):
                canon_lang = "en-US"
                if not en:
                    en = rw
            else:
                canon_lang = "rw-RW"
            if not rw or not en:
                continue
            rel_s = max(0.0, min(dur - 0.1, float(item.get("start", 0.0))))
            rel_e = max(rel_s + 0.4, min(dur, float(item.get("end", rel_s + 2.5))))
            abs_s = round(c_start + rel_s, 3)
            abs_e = round(min(c_end, c_start + rel_e), 3)
            if abs_e <= abs_s + 0.15:
                continue
            out.append(
                SubtitleCue(
                    id=str(uuid.uuid4())[:8],
                    index=0,
                    start=abs_s,
                    end=abs_e,
                    rw=wrap_caption_lines(rw),
                    en=wrap_caption_lines(en),
                    detected_language=canon_lang,
                    confidence=0.92,
                )
            )
        return out

    recovered: List[SubtitleCue] = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [
            pool.submit(_process_chunk, idx, cs, ce)
            for idx, (cs, ce) in enumerate(chunks)
        ]
        for fut in as_completed(futures):
            try:
                recovered.extend(fut.result())
            except Exception as err:
                logger.warning("Speech gap recovery chunk failed: %s", err)

    if not recovered:
        return normalize_cue_timings(existing_cues), 0

    # Keep all existing cues and add recovered cues that don't heavily overlap an existing cue
    merged: List[SubtitleCue] = list(existing_cues)
    for rc in sorted(recovered, key=lambda c: c.start):
        overlaps_existing = any(
            (min(rc.end, ec.end) - max(rc.start, ec.start)) > 0.6
            for ec in existing_cues
        )
        if not overlaps_existing:
            merged.append(rc)

    merged.sort(key=lambda c: (c.start, c.end))
    return normalize_cue_timings(merged), len(recovered)
