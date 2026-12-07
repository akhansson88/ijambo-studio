from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import time
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlencode

import requests

from .config import get_settings

logger = logging.getLogger(__name__)

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
YOUTUBE_CHANNELS_URL = "https://www.googleapis.com/youtube/v3/channels"
YOUTUBE_UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
YOUTUBE_CAPTIONS_UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/captions"

YOUTUBE_SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.force-ssl",
    "https://www.googleapis.com/auth/youtube.readonly",
]


def is_youtube_oauth_configured() -> bool:
    s = get_settings()
    return bool(s.youtube_client_id and s.youtube_client_secret)


def _state_secret() -> bytes:
    s = get_settings()
    seed = f"{s.youtube_client_secret}:{s.gcp_project_id}:ijambo-yt-state"
    return seed.encode("utf-8")


def sign_oauth_state(uid: str, return_url: str = "") -> str:
    payload = json.dumps(
        {"uid": uid, "ts": int(time.time()), "ret": return_url},
        separators=(",", ":"),
    )
    import base64

    b64 = base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii")
    sig = hmac.new(_state_secret(), b64.encode("ascii"), hashlib.sha256).hexdigest()[:32]
    return f"{b64}.{sig}"


def verify_oauth_state(state: str, max_age_sec: int = 1800) -> Dict[str, Any]:
    import base64

    parts = (state or "").split(".", 1)
    if len(parts) != 2:
        raise ValueError("Invalid OAuth state.")
    b64, sig = parts
    expected = hmac.new(_state_secret(), b64.encode("ascii"), hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(sig, expected):
        raise ValueError("OAuth state signature mismatch.")
    data = json.loads(base64.urlsafe_b64decode(b64.encode("ascii")).decode("utf-8"))
    if time.time() - int(data.get("ts", 0)) > max_age_sec:
        raise ValueError("OAuth state expired. Please reconnect YouTube.")
    return data


def build_youtube_auth_url(uid: str, return_url: str = "") -> str:
    s = get_settings()
    if not is_youtube_oauth_configured():
        raise RuntimeError(
            "YouTube direct upload is not configured yet (missing YouTube OAuth client credentials)."
        )
    params = {
        "client_id": s.youtube_client_id,
        "redirect_uri": s.youtube_redirect_uri,
        "response_type": "code",
        "scope": " ".join(YOUTUBE_SCOPES),
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
        "state": sign_oauth_state(uid, return_url=return_url or s.public_frontend_url),
    }
    return f"{GOOGLE_AUTH_URL}?{urlencode(params)}"


def exchange_code_for_tokens(code: str) -> Dict[str, Any]:
    s = get_settings()
    resp = requests.post(
        GOOGLE_TOKEN_URL,
        data={
            "code": code,
            "client_id": s.youtube_client_id,
            "client_secret": s.youtube_client_secret,
            "redirect_uri": s.youtube_redirect_uri,
            "grant_type": "authorization_code",
        },
        timeout=30,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"Google OAuth token exchange failed ({resp.status_code}): {resp.text[:300]}")
    tok = resp.json()
    tok["expires_at"] = int(time.time()) + int(tok.get("expires_in", 3600)) - 60
    return tok


def refresh_access_token(token_data: Dict[str, Any]) -> Dict[str, Any]:
    if int(token_data.get("expires_at", 0)) > int(time.time()) + 30 and token_data.get("access_token"):
        return token_data
    refresh_token = token_data.get("refresh_token")
    if not refresh_token:
        raise RuntimeError("YouTube session expired. Please reconnect your YouTube account.")
    s = get_settings()
    resp = requests.post(
        GOOGLE_TOKEN_URL,
        data={
            "client_id": s.youtube_client_id,
            "client_secret": s.youtube_client_secret,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        },
        timeout=30,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"Failed refreshing YouTube token ({resp.status_code}): {resp.text[:300]}")
    fresh = resp.json()
    updated = dict(token_data)
    updated["access_token"] = fresh["access_token"]
    updated["expires_at"] = int(time.time()) + int(fresh.get("expires_in", 3600)) - 60
    return updated


def fetch_channel_info(access_token: str) -> Dict[str, str]:
    resp = requests.get(
        YOUTUBE_CHANNELS_URL,
        params={"part": "snippet", "mine": "true"},
        headers={"Authorization": f"Bearer {access_token}"},
        timeout=20,
    )
    if resp.status_code != 200:
        logger.warning("Could not fetch YouTube channel info: %s", resp.text[:250])
        return {"channel_id": "", "channel_title": "Connected YouTube Account", "thumbnail": ""}
    items = resp.json().get("items") or []
    if not items:
        return {"channel_id": "", "channel_title": "YouTube Account (no channel yet)", "thumbnail": ""}
    item = items[0]
    snippet = item.get("snippet") or {}
    thumbs = snippet.get("thumbnails") or {}
    thumb_url = (thumbs.get("default") or thumbs.get("medium") or {}).get("url", "")
    return {
        "channel_id": item.get("id", ""),
        "channel_title": snippet.get("title", "YouTube Channel"),
        "thumbnail": thumb_url,
    }


def upload_video_to_youtube(
    access_token: str,
    video_path: str,
    title: str,
    description: str,
    privacy_status: str = "unlisted",
    tags: Optional[List[str]] = None,
    on_progress: Optional[Callable[[int, int], None]] = None,
) -> Dict[str, str]:
    """
    Upload MP4 video to the authenticated user's YouTube channel using
    YouTube Data API v3 resumable upload protocol.
    """
    if privacy_status not in ("private", "unlisted", "public"):
        privacy_status = "unlisted"

    file_size = os.path.getsize(video_path)
    metadata = {
        "snippet": {
            "title": (title or "Ijambo Studio Sermon")[:100],
            "description": (description or "Subtitled and translated with Ijambo Studio (https://ijambo-studio.netlify.app).")[:4800],
            "tags": tags or ["Ijambo Studio", "Sermon", "Kinyarwanda", "Gospel"],
            "categoryId": "22",  # People & Blogs / Ministry
        },
        "status": {
            "privacyStatus": privacy_status,
            "selfDeclaredMadeForKids": False,
        },
    }

    init_resp = requests.post(
        YOUTUBE_UPLOAD_URL,
        params={"uploadType": "resumable", "part": "snippet,status"},
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json; charset=UTF-8",
            "X-Upload-Content-Length": str(file_size),
            "X-Upload-Content-Type": "video/mp4",
        },
        data=json.dumps(metadata).encode("utf-8"),
        timeout=30,
    )
    if init_resp.status_code == 401:
        raise RuntimeError(
            "YouTube authorization expired or was revoked. Please click Disconnect and reconnect your YouTube channel."
        )
    if init_resp.status_code not in (200, 201):
        raise RuntimeError(f"YouTube upload init failed ({init_resp.status_code}): {init_resp.text[:400]}")

    upload_uri = init_resp.headers.get("Location")
    if not upload_uri:
        raise RuntimeError("YouTube resumable upload did not return an upload Location URI.")

    if on_progress:
        on_progress(0, file_size)

    # Stream in 2 MB chunks (multiple of 256 KiB as required by YouTube resumable uploads)
    # so the UI receives smooth, real-time progress updates even on short/medium sermon clips.
    chunk_size = 2 * 1024 * 1024
    video_data = None
    with open(video_path, "rb") as f:
        offset = 0
        while offset < file_size:
            f.seek(offset)
            chunk = f.read(chunk_size)
            if not chunk:
                break
            end_byte = offset + len(chunk) - 1
            put_resp = None
            last_exc: Optional[Exception] = None
            for attempt in range(3):
                try:
                    put_resp = requests.put(
                        upload_uri,
                        headers={
                            "Authorization": f"Bearer {access_token}",
                            "Content-Length": str(len(chunk)),
                            "Content-Range": f"bytes {offset}-{end_byte}/{file_size}",
                            "Content-Type": "video/mp4",
                        },
                        data=chunk,
                        timeout=300,
                    )
                    if put_resp.status_code in (200, 201, 308):
                        break
                    if put_resp.status_code in (500, 502, 503, 504) and attempt < 2:
                        time.sleep(1.5 * (attempt + 1))
                        continue
                    break
                except requests.RequestException as exc:
                    last_exc = exc
                    if attempt < 2:
                        time.sleep(1.5 * (attempt + 1))
                        continue
                    raise RuntimeError(f"Network error during YouTube upload: {exc}") from exc

            if put_resp is None:
                raise RuntimeError(f"YouTube upload failed: {last_exc}")

            if put_resp.status_code in (200, 201):
                video_data = put_resp.json()
                if on_progress:
                    on_progress(file_size, file_size)
                break
            if put_resp.status_code == 308:
                # Honor Google's Range header if present (e.g. "bytes=0-2097151")
                rng = put_resp.headers.get("Range") or ""
                if rng.startswith("bytes=") and "-" in rng:
                    try:
                        acked_end = int(rng.split("-", 1)[1])
                        offset = acked_end + 1
                    except ValueError:
                        offset += len(chunk)
                else:
                    offset += len(chunk)
                if on_progress:
                    on_progress(min(offset, file_size), file_size)
                continue
            raise RuntimeError(f"YouTube upload chunk failed ({put_resp.status_code}): {put_resp.text[:400]}")

    if not video_data or not video_data.get("id"):
        raise RuntimeError("YouTube upload finished without returning a video ID.")

    vid = video_data["id"]
    actual_privacy = (video_data.get("status") or {}).get("privacyStatus") or privacy_status
    return {
        "video_id": vid,
        "watch_url": f"https://youtu.be/{vid}",
        "studio_url": f"https://studio.youtube.com/video/{vid}/edit",
        "privacy_status": actual_privacy,
        "requested_privacy_status": privacy_status,
    }


def upload_caption_to_youtube(
    access_token: str,
    video_id: str,
    language: str,
    name: str,
    srt_content: str,
) -> Tuple[bool, str]:
    """Upload a UTF-8 SubRip (.srt) caption track directly to a YouTube video."""
    if not srt_content.strip():
        return False, "empty_srt"

    boundary = "ijambo_yt_caption_boundary_98765"
    meta_json = json.dumps(
        {
            "snippet": {
                "videoId": video_id,
                "language": language,
                "name": name,
                "isDraft": False,
            }
        }
    )
    body = (
        f"--{boundary}\r\n"
        f"Content-Type: application/json; charset=UTF-8\r\n\r\n"
        f"{meta_json}\r\n"
        f"--{boundary}\r\n"
        f"Content-Type: application/octet-stream\r\n\r\n"
        f"{srt_content.lstrip(chr(0xFEFF))}\r\n"
        f"--{boundary}--\r\n"
    ).encode("utf-8")

    last_resp = None
    for attempt in range(3):
        resp = requests.post(
            YOUTUBE_CAPTIONS_UPLOAD_URL,
            params={"part": "snippet", "uploadType": "multipart"},
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": f"multipart/related; boundary={boundary}",
            },
            data=body,
            timeout=60,
        )
        last_resp = resp
        if resp.status_code in (200, 201):
            return True, resp.json().get("id", "ok")
        if resp.status_code in (404, 500, 502, 503, 504) and attempt < 2:
            time.sleep(2.0)
            continue
        break

    logger.warning(
        "YouTube caption upload (%s) failed (%d): %s",
        language,
        last_resp.status_code if last_resp is not None else 0,
        (last_resp.text[:300] if last_resp is not None else "no response"),
    )
    return (
        False,
        f"HTTP {last_resp.status_code if last_resp is not None else 0}: "
        f"{(last_resp.text[:160] if last_resp is not None else 'no response')}",
    )
