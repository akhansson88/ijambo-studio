from __future__ import annotations

import math
import re
import uuid
from dataclasses import dataclass
from typing import Iterable, List, Sequence, Tuple

from .models import SubtitleCue

MAX_CHARS_PER_LINE = 42
MAX_LINES_PER_CUE = 2
MAX_CHARS_PER_CUE = MAX_CHARS_PER_LINE * MAX_LINES_PER_CUE  # 84
MIN_CUE_DURATION = 1.2
MAX_CUE_DURATION = 6.5

SRT_TIMESTAMP_RE = re.compile(
    r"^(?P<sh>\d{2}):(?P<sm>\d{2}):(?P<ss>\d{2}),(?P<sms>\d{3}) --> "
    r"(?P<eh>\d{2}):(?P<em>\d{2}):(?P<es>\d{2}),(?P<ems>\d{3})$"
)


@dataclass
class TimedWord:
    word: str
    start: float
    end: float
    language_code: str = "rw-RW"
    confidence: float = 1.0


def format_srt_timestamp(seconds: float) -> str:
    """Format seconds into strict YouTube SubRip timestamp HH:MM:SS,mmm."""
    clamped = max(0.0, float(seconds))
    total_ms = int(round(clamped * 1000))
    ms = total_ms % 1000
    total_sec = total_ms // 1000
    sec = total_sec % 60
    total_min = total_sec // 60
    minute = total_min % 60
    hour = total_min // 60
    return f"{hour:02d}:{minute:02d}:{sec:02d},{ms:03d}"


def parse_srt_timestamp(ts: str) -> float:
    parts = ts.strip().split(",")
    if len(parts) != 2:
        raise ValueError(f"Invalid SRT timestamp: {ts}")
    hms = parts[0].split(":")
    if len(hms) != 3:
        raise ValueError(f"Invalid SRT timestamp: {ts}")
    hours, minutes, seconds = int(hms[0]), int(hms[1]), int(hms[2])
    ms = int(parts[1])
    return hours * 3600.0 + minutes * 60.0 + seconds + ms / 1000.0


def wrap_caption_lines(
    text: str,
    max_chars_per_line: int = MAX_CHARS_PER_LINE,
    max_lines: int = MAX_LINES_PER_CUE,
) -> str:
    """Wrap caption text cleanly into at most 2 balanced lines of <= 42 chars."""
    clean = re.sub(r"\s+", " ", text or "").strip()
    if not clean:
        return ""
    if len(clean) <= max_chars_per_line:
        return clean

    words = clean.split(" ")
    lines: List[str] = []
    current: List[str] = []

    for word in words:
        candidate = (" ".join(current + [word])).strip()
        if len(candidate) <= max_chars_per_line or not current:
            current.append(word)
        else:
            lines.append(" ".join(current))
            current = [word]
    if current:
        lines.append(" ".join(current))

    if len(lines) <= max_lines:
        # Try balancing two lines visually for better subtitle readability
        if len(lines) == 2:
            best = _balance_two_lines(words, max_chars_per_line)
            if best:
                return best
        return "\n".join(lines)

    # More than max_lines: merge into max_lines respecting boundary as tightly as possible
    combined = " ".join(lines)
    if len(combined) <= max_chars_per_line * max_lines:
        best = _balance_two_lines(words, max_chars_per_line)
        if best:
            return best

    # Hard cap to max_lines lines without dropping words unless impossibly long
    first_line: List[str] = []
    idx = 0
    while idx < len(words):
        cand = " ".join(first_line + [words[idx]])
        if len(cand) <= max_chars_per_line or not first_line:
            first_line.append(words[idx])
            idx += 1
        else:
            break
    rest = " ".join(words[idx:]).strip()
    if rest:
        if len(rest) > max_chars_per_line:
            # Trim gracefully at word boundary if overflow
            rest = _truncate_to_limit(rest, max_chars_per_line)
        return f"{' '.join(first_line)}\n{rest}"
    return " ".join(first_line)


def _balance_two_lines(words: List[str], limit: int) -> str | None:
    best_split: Tuple[str, str] | None = None
    best_diff = 10**9
    for i in range(1, len(words)):
        l1 = " ".join(words[:i])
        l2 = " ".join(words[i:])
        if len(l1) <= limit and len(l2) <= limit:
            diff = abs(len(l1) - len(l2))
            if diff < best_diff:
                best_diff = diff
                best_split = (l1, l2)
    if best_split:
        return f"{best_split[0]}\n{best_split[1]}"
    return None


def _truncate_to_limit(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0].strip()
    return cut if cut else text[:limit]


def segment_words_to_cues(
    words: Sequence[TimedWord],
    max_chars: int = MAX_CHARS_PER_CUE,
    min_duration: float = MIN_CUE_DURATION,
    max_duration: float = MAX_CUE_DURATION,
    pause_split_threshold: float = 0.85,
) -> List[SubtitleCue]:
    """
    Group word-level timestamps into YouTube-readable subtitle cues:
    - <= 42 chars/line, <= 2 lines (84 chars total)
    - Cue duration between 1.2s and 6.5s (respecting zero overlap with next cue)
    - Splits naturally on punctuation or speaker pauses
    """
    filtered = [w for w in words if (w.word or "").strip()]
    if not filtered:
        return []

    filtered.sort(key=lambda w: (w.start, w.end))

    groups: List[List[TimedWord]] = []
    buf: List[TimedWord] = []

    for w in filtered:
        if not buf:
            buf.append(w)
            continue

        prev = buf[-1]
        gap = w.start - prev.end
        prospective_text = " ".join(item.word.strip() for item in buf + [w])
        prospective_dur = max(w.end, w.start + 0.05) - buf[0].start
        ends_sentence = bool(re.search(r"[.!?]$", prev.word.strip()))
        ends_clause = bool(re.search(r"[,;:]$", prev.word.strip()))
        current_dur = max(prev.end, prev.start + 0.05) - buf[0].start

        lang_changed = (prev.language_code or "rw-RW").lower() != (w.language_code or "rw-RW").lower()
        should_split = (
            lang_changed
            or len(prospective_text) > max_chars
            or prospective_dur > max_duration
            or gap >= pause_split_threshold
            or (ends_sentence and current_dur >= min_duration)
            or (ends_clause and current_dur >= 3.2 and len(prospective_text) > MAX_CHARS_PER_LINE)
        )

        if should_split:
            groups.append(buf)
            buf = [w]
        else:
            buf.append(w)

    if buf:
        groups.append(buf)

    raw_cues: List[SubtitleCue] = []
    for idx, grp in enumerate(groups, start=1):
        start = max(0.0, grp[0].start)
        end = max(grp[-1].end, start + 0.25)
        text = " ".join(item.word.strip() for item in grp)
        wrapped = wrap_caption_lines(text)
        confs = [item.confidence for item in grp if item.confidence is not None]
        avg_conf = round(sum(confs) / len(confs), 3) if confs else None
        raw_cues.append(
            SubtitleCue(
                id=str(uuid.uuid4())[:8],
                index=idx,
                start=round(start, 3),
                end=round(end, 3),
                rw=wrapped,
                en="",
                detected_language=grp[0].language_code or "rw-RW",
                confidence=avg_conf,
            )
        )

    return normalize_cue_timings(raw_cues, min_duration=min_duration, max_duration=max_duration)


def normalize_cue_timings(
    cues: Iterable[SubtitleCue],
    min_duration: float = MIN_CUE_DURATION,
    max_duration: float = MAX_CUE_DURATION,
) -> List[SubtitleCue]:
    """
    Enforce strictly monotonic, non-overlapping timestamps:
    - start < end
    - prev.end <= next.start
    - Expands ultra-short cues up to min_duration when gap allows
    - Caps cues at max_duration
    - Sequential 1-based numbering
    """
    items = [c.model_copy(deep=True) for c in cues]
    items.sort(key=lambda c: (c.start, c.end))

    normalized: List[SubtitleCue] = []
    for i, cue in enumerate(items):
        start = max(0.0, round(float(cue.start), 3))
        if normalized and start < normalized[-1].end:
            start = normalized[-1].end

        end = round(float(cue.end), 3)
        if end <= start:
            end = round(start + min_duration, 3)

        dur = end - start
        if dur < min_duration:
            target_end = round(start + min_duration, 3)
            if i + 1 < len(items):
                next_start = max(start + 0.1, round(float(items[i + 1].start), 3))
                end = min(target_end, next_start)
            else:
                end = target_end
        elif dur > max_duration:
            end = round(start + max_duration, 3)

        if end <= start:
            end = round(start + 0.1, 3)

        # Ensure next cue won't overlap even after min_duration expansion
        cue.start = round(start, 3)
        cue.end = round(end, 3)
        cue.index = len(normalized) + 1
        normalized.append(cue)

    # Final safety pass: clamp prev.end <= next.start strictly at millisecond resolution
    for i in range(len(normalized) - 1):
        curr = normalized[i]
        nxt = normalized[i + 1]
        if curr.end > nxt.start:
            curr.end = nxt.start
        if curr.end <= curr.start:
            # Push next start by 10ms only if completely collapsed
            curr.end = round(curr.start + 0.05, 3)
            if nxt.start < curr.end:
                nxt.start = curr.end
            if nxt.end <= nxt.start:
                nxt.end = round(nxt.start + 0.1, 3)

    return normalized


def serialize_srt(cues: Sequence[SubtitleCue], track: str = "rw") -> str:
    """
    Serialize cues into strict YouTube-compliant UTF-8 (no BOM) SubRip (.srt).
    track: "rw" for Kinyarwanda, "en" for English.
    """
    if track not in ("rw", "en"):
        raise ValueError(f"Unsupported track '{track}'. Must be 'rw' or 'en'.")

    valid_cues = [
        c for c in cues if (getattr(c, track) or "").strip()
    ]
    ordered = normalize_cue_timings(valid_cues)

    blocks: List[str] = []
    for seq_idx, cue in enumerate(ordered, start=1):
        text = wrap_caption_lines(getattr(cue, track))
        if not text:
            continue
        start_ts = format_srt_timestamp(cue.start)
        end_ts = format_srt_timestamp(cue.end)
        # Guard against equal millisecond rounding
        if start_ts == end_ts:
            end_ts = format_srt_timestamp(cue.start + 0.1)
        blocks.append(f"{seq_idx}\n{start_ts} --> {end_ts}\n{text}")

    if not blocks:
        return ""

    # Standard UTF-8 (no BOM), LF newlines, blank line separating every cue block, trailing newline
    content = "\n\n".join(blocks) + "\n"
    return content.lstrip("\ufeff")


def validate_srt(srt_text: str) -> Tuple[bool, List[str]]:
    """
    Validate a SubRip (.srt) string against YouTube Studio compliance rules:
    - No UTF-8 BOM
    - Sequential 1-based numbering (1, 2, 3...)
    - Exact HH:MM:SS,mmm --> HH:MM:SS,mmm timestamps
    - Monotonically increasing, non-overlapping timestamps (start < end, prev_end <= next_start)
    - Blank line between blocks
    - Warns/flags empty caption blocks
    """
    errors: List[str] = []
    if srt_text.startswith("\ufeff"):
        errors.append("File contains a UTF-8 BOM; must be plain UTF-8 without BOM.")

    stripped = srt_text.strip()
    if not stripped:
        return True, errors

    normalized = srt_text.replace("\r\n", "\n").strip()
    blocks = re.split(r"\n\n+", normalized)

    prev_end: float = -1.0
    for expected_idx, block in enumerate(blocks, start=1):
        lines = block.split("\n")
        if len(lines) < 3:
            errors.append(f"Cue {expected_idx}: malformed block (fewer than 3 lines).")
            continue

        index_line = lines[0].strip()
        if not index_line.isdigit() or int(index_line) != expected_idx:
            errors.append(
                f"Cue {expected_idx}: expected index {expected_idx}, got '{index_line}'."
            )

        ts_line = lines[1].strip()
        match = SRT_TIMESTAMP_RE.match(ts_line)
        if not match:
            errors.append(f"Cue {expected_idx}: invalid timestamp format '{ts_line}'.")
            continue

        start_str, end_str = ts_line.split(" --> ")
        start_s = parse_srt_timestamp(start_str)
        end_s = parse_srt_timestamp(end_str)

        if end_s <= start_s:
            errors.append(
                f"Cue {expected_idx}: end timestamp ({end_str}) must be after start ({start_str})."
            )
        if prev_end > start_s + 1e-6:
            errors.append(
                f"Cue {expected_idx}: overlaps previous cue (prev_end={prev_end:.3f}s > start={start_s:.3f}s)."
            )
        prev_end = end_s

        body_lines = [l for l in lines[2:] if l.strip()]
        if not body_lines:
            errors.append(f"Cue {expected_idx}: empty caption text.")

    return len(errors) == 0, errors


def estimate_credits(
    duration_seconds: float,
    mode: str = "standard",
    enable_dubbing: bool = True,
) -> Tuple[int, int]:
    """
    Returns (total_credits, dubbing_addon_credits).
    1 credit = 1 minute in Standard subtitle mode.
    0.5 credits/min in Dynamic Batch economy mode (minimum 1 credit).
    Gemini Auto-Dubbing adds +1 credit per minute.
    """
    minutes = max(1, math.ceil(duration_seconds / 60.0))
    if mode == "dynamic_batch":
        base = max(1, math.ceil(minutes * 0.5))
    else:
        base = minutes
    dub_addon = minutes if enable_dubbing else 0
    return base + dub_addon, dub_addon
