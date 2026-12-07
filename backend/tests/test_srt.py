from __future__ import annotations

import pytest

from app.media import SpeechSegment, map_compact_time_to_original
from app.models import SubtitleCue
from app.srt import (
    MAX_CHARS_PER_LINE,
    TimedWord,
    estimate_credits,
    format_srt_timestamp,
    normalize_cue_timings,
    parse_srt_timestamp,
    segment_words_to_cues,
    serialize_srt,
    validate_srt,
    wrap_caption_lines,
)
from app.stt import is_kinyarwanda_code


def test_format_and_parse_srt_timestamp():
    assert format_srt_timestamp(0.0) == "00:00:00,000"
    assert format_srt_timestamp(3.456) == "00:00:03,456"
    assert format_srt_timestamp(3661.005) == "01:01:01,005"
    assert abs(parse_srt_timestamp("01:01:01,005") - 3661.005) < 1e-6


def test_wrap_caption_lines_enforces_youtube_42_char_two_line_limit():
    long_text = (
        "Yesu Kristo ni we nzira n'ukuri n'ubugingo, nta muntu ujya kwa Data atanyuzeho."
    )
    wrapped = wrap_caption_lines(long_text)
    lines = wrapped.split("\n")
    assert len(lines) <= 2
    for line in lines:
        assert len(line) <= MAX_CHARS_PER_LINE


def test_serialize_srt_produces_valid_non_overlapping_youtube_subrip():
    # Deliberately supply unsorted and slightly overlapping cues
    cues = [
        SubtitleCue(
            id="c2",
            index=2,
            start=4.100,
            end=7.800,
            rw="Ijambo ry'Imana rirakomeye cyane muri iki gihe.",
            en="The Word of God is deeply powerful in this generation.",
        ),
        SubtitleCue(
            id="c1",
            index=1,
            start=1.000,
            end=4.500,  # Overlaps c2 start=4.100
            rw="Muraho neza bene Data mu izina rya Yesu Kristo.",
            en="Peace to you, brothers and sisters, in the name of Jesus Christ.",
        ),
        SubtitleCue(
            id="c3",
            index=3,
            start=8.000,
            end=8.400,  # Ultra-short cue (<1.2s) should expand cleanly without overlapping
            rw="Amen!",
            en="Amen!",
        ),
    ]

    rw_srt = serialize_srt(cues, track="rw")
    en_srt = serialize_srt(cues, track="en")

    # Strict UTF-8 without BOM
    assert not rw_srt.startswith("\ufeff")
    assert not en_srt.startswith("\ufeff")
    assert rw_srt.encode("utf-8")
    assert en_srt.encode("utf-8")

    ok_rw, errs_rw = validate_srt(rw_srt)
    ok_en, errs_en = validate_srt(en_srt)
    assert ok_rw, f"Kinyarwanda SRT invalid: {errs_rw}"
    assert ok_en, f"English SRT invalid: {errs_en}"

    # Verify sequential numbering 1, 2, 3 and synchronized timestamps across both files
    rw_blocks = rw_srt.strip().split("\n\n")
    en_blocks = en_srt.strip().split("\n\n")
    assert len(rw_blocks) == 3
    assert len(en_blocks) == 3
    for i in range(3):
        rw_lines = rw_blocks[i].split("\n")
        en_lines = en_blocks[i].split("\n")
        assert rw_lines[0] == str(i + 1)
        assert en_lines[0] == str(i + 1)
        assert rw_lines[1] == en_lines[1]  # Identical synced timestamps


def test_validate_srt_detects_overlaps_bom_and_bad_indices():
    overlapping = (
        "1\n00:00:01,000 --> 00:00:05,000\nFirst line\n\n"
        "2\n00:00:04,500 --> 00:00:07,000\nOverlapping line\n"
    )
    ok, errs = validate_srt(overlapping)
    assert not ok
    assert any("overlaps" in e.lower() for e in errs)

    with_bom = "\ufeff1\n00:00:01,000 --> 00:00:03,000\nHello\n"
    ok_bom, errs_bom = validate_srt(with_bom)
    assert not ok_bom
    assert any("bom" in e.lower() for e in errs_bom)


def test_segment_words_to_cues_respects_duration_and_non_overlap():
    words = [
        TimedWord("Imana", 0.5, 0.9),
        TimedWord("ishimwe", 0.95, 1.4),
        TimedWord("cyane.", 1.45, 1.9),
        TimedWord("Uyu", 3.5, 3.8),
        TimedWord("munsi", 3.85, 4.2),
        TimedWord("turiga", 4.25, 4.7),
        TimedWord("ku", 4.75, 4.9),
        TimedWord("byahishuwe.", 4.95, 5.6),
    ]
    cues = segment_words_to_cues(words)
    assert len(cues) == 2
    assert cues[0].end <= cues[1].start
    assert 1.2 <= (cues[0].end - cues[0].start) <= 6.5
    assert 1.2 <= (cues[1].end - cues[1].start) <= 6.5


def test_kinyarwanda_language_code_filter():
    assert is_kinyarwanda_code("rw-RW")
    assert is_kinyarwanda_code("rw")
    assert is_kinyarwanda_code("rn-BI")
    assert not is_kinyarwanda_code("en-US")
    assert not is_kinyarwanda_code("fr-FR")
    assert not is_kinyarwanda_code("sw-KE")


def test_vad_compact_to_original_timestamp_mapping():
    segments = [
        SpeechSegment(orig_start=45.0, orig_end=55.0, compact_start=0.0, compact_end=10.0),
        SpeechSegment(orig_start=120.0, orig_end=140.0, compact_start=10.5, compact_end=30.5),
    ]
    assert map_compact_time_to_original(2.5, segments) == 47.5
    assert map_compact_time_to_original(15.5, segments) == 125.0
    # Spacer between segments snaps cleanly to next segment start
    assert map_compact_time_to_original(10.2, segments) == 120.0


def test_credit_estimation_standard_vs_dynamic():
    std_total, dub_addon = estimate_credits(600, "standard", enable_dubbing=True)
    assert std_total == 20  # 10 min STT + 10 min Ijambo Auto-Dub
    assert dub_addon == 10

    dyn_total, dyn_dub = estimate_credits(600, "dynamic_batch", enable_dubbing=False)
    assert dyn_total == 5  # 0.5 credits/min in economy mode
    assert dyn_dub == 0


def test_compute_uncovered_speech_gaps_detects_missing_speech_over_music():
    from app.llm import compute_uncovered_speech_gaps

    segments = [
        SpeechSegment(orig_start=0.0, orig_end=109.0, compact_start=0.0, compact_end=109.0),
        SpeechSegment(orig_start=109.0, orig_end=180.0, compact_start=109.5, compact_end=180.5),
    ]
    existing = [
        SubtitleCue(id="c1", index=1, start=109.2, end=145.0, rw="Nshimiye ubuyobozi.", en="I thank leadership."),
        SubtitleCue(id="c2", index=2, start=145.0, end=179.6, rw="Dukeneye ihishurirwa.", en="We need revelation."),
    ]
    gaps = compute_uncovered_speech_gaps(segments, existing, min_gap_sec=4.5)
    assert len(gaps) == 1
    assert gaps[0][0] == 0.0
    assert 107.5 <= gaps[0][1] <= 109.0
