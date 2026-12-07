from __future__ import annotations

import json
import os
import tempfile

from fastapi.testclient import TestClient

from app.auth import AuthenticatedUser, get_current_user
from app.main import app
from app.models import JobStage, SermonJob, SubtitleCue, UserProfile, YouTubeUploadRequest


def test_youtube_upload_request_compat():
    req_new = YouTubeUploadRequest(
        title="Test Sermon",
        description="Desc",
        privacy_status="public",
        include_dub=True,
        upload_rw_captions=True,
        upload_en_captions=False,
        tags=["Test"],
    )
    assert req_new.tags == ["Test"]
    assert req_new.should_upload_rw is True
    assert req_new.should_upload_en is False

    req_legacy = YouTubeUploadRequest(
        upload_rw_subtitles=False,
        upload_en_subtitles=True,
    )
    assert req_legacy.tags is None
    assert req_legacy.should_upload_rw is False
    assert req_legacy.should_upload_en is True


def test_youtube_upload_stream_endpoint(monkeypatch):
    fake_user = AuthenticatedUser(
        uid="test-uid",
        email="test@example.com",
        display_name="Test",
        profile=UserProfile(uid="test-uid", email="test@example.com"),
    )
    app.dependency_overrides[get_current_user] = lambda: fake_user

    fake_job = SermonJob(
        id="job123",
        uid="test-uid",
        title="Test Video",
        filename="test.mp4",
        stage=JobStage.ready,
        video_storage_path="users/test-uid/videos/job123/source.mp4",
        cues=[
            SubtitleCue(
                id="c1",
                index=1,
                start=0.0,
                end=2.5,
                rw="Muraho neza",
                en="Hello well",
            )
        ],
    )

    tmp_dir = tempfile.mkdtemp(prefix="ijambo_test_yt_")
    tmp_mp4 = os.path.join(tmp_dir, "out.mp4")
    with open(tmp_mp4, "wb") as f:
        f.write(b"\x00" * 4096)

    class _FakeStore:
        def get_job(self, job_id: str):
            return fake_job if job_id == "job123" else None

        def get_youtube_tokens(self, uid: str):
            return {"access_token": "tok", "expires_at": 9999999999}

        def save_youtube_tokens(self, uid: str, tok: dict):
            pass

        def save_job(self, job: SermonJob):
            pass

    monkeypatch.setattr("app.main.get_store", lambda: _FakeStore())
    monkeypatch.setattr("app.main.is_youtube_oauth_configured", lambda: True)
    monkeypatch.setattr("app.main.refresh_access_token", lambda tok: tok)
    monkeypatch.setattr(
        "app.main._render_job_mp4_to_temp",
        lambda job, include_dub, on_progress=None: (tmp_dir, tmp_mp4, "out.mp4"),
    )

    def _fake_upload(
        access_token, video_path, title, description, privacy_status, tags, on_progress=None
    ):
        if on_progress:
            on_progress(2048, 4096)
            on_progress(4096, 4096)
        return {
            "video_id": "vid_abc123",
            "watch_url": "https://youtu.be/vid_abc123",
            "studio_url": "https://studio.youtube.com/video/vid_abc123/edit",
            "privacy_status": privacy_status,
            "requested_privacy_status": privacy_status,
        }

    monkeypatch.setattr("app.main.upload_video_to_youtube", _fake_upload)
    monkeypatch.setattr(
        "app.main.upload_caption_to_youtube", lambda **kwargs: (True, "cap_id")
    )

    try:
        client = TestClient(app)
        resp = client.post(
            "/api/jobs/job123/upload-youtube/stream",
            json={
                "title": "My Sermon",
                "description": "Description",
                "privacy_status": "public",
                "include_dub": True,
                "upload_rw_captions": True,
                "upload_en_captions": True,
            },
        )
        assert resp.status_code == 200
        events = [json.loads(line) for line in resp.text.strip().splitlines() if line.strip()]
        types = [e["type"] for e in events]
        assert "progress" in types
        assert types[-1] == "done"
        result = events[-1]["result"]
        assert result["video_id"] == "vid_abc123"
        assert result["captions_uploaded"] == ["rw", "en"]
    finally:
        app.dependency_overrides.clear()
