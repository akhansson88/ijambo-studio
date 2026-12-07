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


def test_multilingual_supported_languages_and_no_dub_for_french_or_english():
    from app.dubbing import should_dub_cue
    from app.stt import normalize_supported_language

    assert normalize_supported_language("rw-RW") == "rw-RW"
    assert normalize_supported_language("rn-BI") == "rw-RW"
    assert normalize_supported_language("fr-FR") == "fr-FR"
    assert normalize_supported_language("fr-CA") == "fr-FR"
    assert normalize_supported_language("en-US") == "en-US"
    assert normalize_supported_language("en-GB") == "en-US"
    assert normalize_supported_language("sw-KE") is None
    assert normalize_supported_language("es-ES") is None

    rw_cue = SubtitleCue(
        id="c_rw", index=1, start=1.0, end=4.0,
        rw="Imana ishimwe cyane.", en="Praise be to God.",
        detected_language="rw-RW",
    )
    fr_cue = SubtitleCue(
        id="c_fr", index=2, start=4.2, end=7.0,
        rw="Que Dieu vous bénisse abondamment.", en="May God bless you abundantly.",
        detected_language="fr-FR",
    )
    en_cue = SubtitleCue(
        id="c_en", index=3, start=7.2, end=10.0,
        rw="Welcome to Nkunda Gospel.", en="Welcome to Nkunda Gospel.",
        detected_language="en-US",
    )
    assert should_dub_cue(rw_cue) is True
    assert should_dub_cue(fr_cue) is False
    assert should_dub_cue(en_cue) is False


def test_segment_words_splits_on_language_transition():
    words = [
        TimedWord("Imana", 0.5, 0.9, language_code="rw-RW"),
        TimedWord("ishimwe.", 0.95, 1.4, language_code="rw-RW"),
        TimedWord("Merci", 1.5, 1.9, language_code="fr-FR"),
        TimedWord("Seigneur.", 1.95, 2.5, language_code="fr-FR"),
        TimedWord("Thank", 2.6, 3.0, language_code="en-US"),
        TimedWord("you", 3.05, 3.3, language_code="en-US"),
        TimedWord("Jesus.", 3.35, 3.9, language_code="en-US"),
    ]
    cues = segment_words_to_cues(words)
    assert len(cues) == 3
    assert cues[0].detected_language == "rw-RW"
    assert cues[1].detected_language == "fr-FR"
    assert cues[2].detected_language == "en-US"


def test_24h_expiry_helpers():
    from app.firebase_store import is_iso_expired, utc_plus_hours_iso

    future_iso = utc_plus_hours_iso(24)
    past_iso = utc_plus_hours_iso(-1)
    assert is_iso_expired(future_iso) is False
    assert is_iso_expired(past_iso) is True
    assert is_iso_expired(None) is False


def test_google_drive_url_parsing_and_youtube_rejection():
    from app.media import (
        _filename_from_content_disposition,
        _parse_drive_confirm_form,
        extract_google_drive_file_id,
    )

    assert (
        extract_google_drive_file_id(
            "https://drive.google.com/file/d/1aBcDeFgHiJkLmNoPqRsTuVwXyZ123/view?usp=sharing"
        )
        == "1aBcDeFgHiJkLmNoPqRsTuVwXyZ123"
    )
    assert (
        extract_google_drive_file_id(
            "https://drive.google.com/file/u/0/d/1aBcDeFgHiJkLmNoPqRsTuVwXyZ123/edit"
        )
        == "1aBcDeFgHiJkLmNoPqRsTuVwXyZ123"
    )
    assert (
        extract_google_drive_file_id(
            "https://drive.google.com/open?id=1aBcDeFgHiJkLmNoPqRsTuVwXyZ123"
        )
        == "1aBcDeFgHiJkLmNoPqRsTuVwXyZ123"
    )
    assert (
        extract_google_drive_file_id(
            "https://drive.usercontent.google.com/download?id=1aBcDeFgHiJkLmNoPqRsTuVwXyZ123&export=download"
        )
        == "1aBcDeFgHiJkLmNoPqRsTuVwXyZ123"
    )

    # YouTube links must be rejected to keep YouTube policy compliance
    with pytest.raises(ValueError, match="YouTube policy"):
        extract_google_drive_file_id("https://www.youtube.com/watch?v=MvybEzw2if0")
    with pytest.raises(ValueError, match="YouTube policy"):
        extract_google_drive_file_id("https://youtu.be/MvybEzw2if0")

    # Folder links must be rejected with a clear message
    with pytest.raises(ValueError, match="folder"):
        extract_google_drive_file_id(
            "https://drive.google.com/drive/folders/1aBcDeFgHiJkLmNoPqRsTuVwXyZ123"
        )

    # Content-Disposition filename parsing
    assert (
        _filename_from_content_disposition(
            'attachment; filename="Sunday_Sermon.mp4"; filename*=UTF-8\'\'Sunday%20Sermon.mp4'
        )
        == "Sunday Sermon.mp4"
    )
    assert (
        _filename_from_content_disposition('attachment; filename="clip.mov"')
        == "clip.mov"
    )

    # Large-file virus-scan confirmation form parsing
    sample_html = (
        '<form id="download-form" action="https://drive.usercontent.google.com/download" method="get">'
        '<input type="hidden" name="id" value="1aBcDeFgHiJkLmNoPqRsTuVwXyZ123">'
        '<input type="hidden" name="export" value="download">'
        '<input type="hidden" name="confirm" value="t">'
        '<input type="hidden" name="uuid" value="abc-123-def">'
        "</form>"
    )
    parsed = _parse_drive_confirm_form(sample_html)
    assert parsed is not None
    action, params = parsed
    assert action == "https://drive.usercontent.google.com/download"
    assert params["uuid"] == "abc-123-def"
    assert params["confirm"] == "t"


def test_youtube_download_endpoint_removed_and_google_drive_registered():
    from app.main import app

    paths = {route.path for route in app.routes}
    assert "/api/jobs/youtube" not in paths
    assert "/api/jobs/google-drive" in paths
    assert "/api/jobs/{job_id}/upload-youtube" in paths
