from __future__ import annotations

import json
import logging
import re
from typing import Callable, Dict, List, Optional, Tuple

from google import genai
from google.genai import types

from .config import get_settings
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
    return json.loads(text)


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

    # --- PASS 1: Kinyarwanda Proofreading + Non-Kinyarwanda Deletion ---
    if on_status:
        on_status("Pass 1/2: Filtering non-Kinyarwanda speech & proofreading Kinyarwanda...", 62)

    pass1_system = f"""You are a senior native Kinyarwanda / Kirundi / Kinyamulenge sermon editor and language verifier.
Your job is Pass 1: proofread raw Speech-to-Text subtitle cues and STRICTLY REMOVE any cue that is NOT genuine spoken Kinyarwanda (or closely related Kirundi/Kinyamulenge).

STRICT RULES:
1. NEVER translate English, French, Swahili, Lingala, or any other language into Kinyarwanda.
2. If a cue is spoken in English, French, Swahili, or another non-Kinyarwanda language, set "keep": false and "rw": "".
3. If a cue is phonetic gibberish, background worship music/singing lyrics hallucinated by ASR, clapping, or meaningless filler syllables, set "keep": false and "rw": "".
4. If a cue contains a mix where a stray foreign word or ASR artifact slipped in next to real Kinyarwanda speech, DELETE the stray foreign/gibberish artifact and keep ONLY the genuine Kinyarwanda part. If nothing genuine remains, set "keep": false.
5. For kept Kinyarwanda cues:
   - Restore natural punctuation, capitalization, proper Kinyarwanda word spacing and apostrophes (e.g., n'abagabo, ry'Imana, y'Imana, k'Uwiteka, mu izina rya Yesu).
   - Use accurate biblical and church terminology: {glossary_str}.
   - Keep text concise and faithful to what the preacher actually said (max 84 characters per cue).
6. Preserve every cue "id" exactly. Do not invent new cues or change cue IDs.

Return JSON with this exact schema:
{{
  "cues": [
    {{"id": "string", "keep": true, "rw": "cleaned Kinyarwanda text"}}
  ]
}}"""

    kept_cues: List[SubtitleCue] = []
    dropped_count = 0

    for start_idx in range(0, len(cues), batch_size):
        batch = cues[start_idx : start_idx + batch_size]
        payload = json.dumps(
            {
                "cues": [
                    {
                        "id": c.id,
                        "start": c.start,
                        "end": c.end,
                        "raw_rw": c.rw.replace("\n", " "),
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
                # Conservative fallback: keep if model omitted it and text looks non-empty
                if cue.rw.strip():
                    kept_cues.append(cue)
                else:
                    dropped_count += 1
                continue

            keep = bool(dec.get("keep", False))
            cleaned = (dec.get("rw") or "").strip()
            if not keep or not cleaned:
                dropped_count += 1
                continue

            updated = cue.model_copy(deep=True)
            updated.rw = wrap_caption_lines(cleaned)
            kept_cues.append(updated)

    if not kept_cues:
        return [], dropped_count

    # --- PASS 2: Natural Sermon English Translation (1:1 Alignment) ---
    if on_status:
        on_status("Pass 2/2: Translating verified Kinyarwanda captions into English...", 74)

    pass2_system = f"""You are an expert bilingual Kinyarwanda-to-English Christian sermon translator for YouTube captions and voice dubbing.
Translate each verified Kinyarwanda cue into clear, natural, reverent sermon English.

STRICT RULES:
1. Maintain strict 1-to-1 alignment with every cue ID and timestamp. Never merge, split, or drop cues.
2. Respect YouTube readability: aim for at most 42 characters per line and at most 2 lines (<= 84 characters total per cue) while preserving the full spiritual meaning.
3. Use surrounding cues in the batch for sentence flow and accurate pronouns, verb tense, and biblical phrasing.
4. Keep names of pastors, churches, and Scripture references accurate: {glossary_str}.
5. Output ONLY natural English (never leave untranslated Kinyarwanda unless it is a proper name).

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
                        "rw": c.rw.replace("\n", " "),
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
