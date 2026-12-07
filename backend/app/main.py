from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import tempfile
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urlencode

from fastapi import (
    BackgroundTasks,
    Depends,
    FastAPI,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
    status,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import (
    FileResponse,
    PlainTextResponse,
    RedirectResponse,
    StreamingResponse,
)

from .auth import AuthenticatedUser, get_current_user
from .billing import (
    create_billing_portal_session,
    create_checkout_session,
    get_plan_catalog,
    handle_stripe_webhook,
)
from .config import get_settings
from .dubbing import (
    AVAILABLE_GEMINI_VOICES,
    generate_synced_dub_track,
    render_export_mp4,
    should_dub_cue,
)
from .firebase_store import get_store, is_iso_expired
from .llm import retranslate_single_cue
from .media import extract_google_drive_file_id, probe_media_duration
from .models import (
    CheckoutRequest,
    CostEstimateRequest,
    CostEstimateResponse,
    GenerateDubRequest,
    GoogleDriveJobRequest,
    JobStage,
    ProcessingMode,
    RetranslateCueRequest,
    RetranslateCueResponse,
    SermonJob,
    UpdateCuesRequest,
    YouTubeUploadRequest,
)
from .pipeline import broker, run_sermon_pipeline_sync
from .srt import estimate_credits, normalize_cue_timings, serialize_srt
from .youtube_upload import (
    build_youtube_auth_url,
    exchange_code_for_tokens,
    fetch_channel_info,
    is_youtube_oauth_configured,
    refresh_access_token,
    upload_caption_to_youtube,
    upload_video_to_youtube,
    verify_oauth_state,
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

settings = get_settings()
app = FastAPI(title=settings.app_name, version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

executor = ThreadPoolExecutor(max_workers=3)


@app.get("/api/health")
def health():
    store = get_store()
    return {
        "status": "ok",
        "service": "ijambo-studio-api",
        "firebase_connected": store.is_firebase,
        "gcp_project": settings.gcp_project_id,
        "stripe_configured": bool(settings.stripe_secret_key),
        "youtube_oauth_configured": is_youtube_oauth_configured(),
        "video_retention_hours": settings.video_retention_hours,
    }


@app.get("/api/plans")
def list_plans():
    return {
        "plans": [p.model_dump() for p in get_plan_catalog()],
        "voices": AVAILABLE_GEMINI_VOICES,
        "free_trial_credits": settings.free_trial_credits,
    }


@app.post("/api/estimate", response_model=CostEstimateResponse)
def estimate_cost(req: CostEstimateRequest):
    minutes = round(req.duration_seconds / 60.0, 2)
    std_cost = round(minutes * settings.standard_stt_rate_usd_per_min, 4)
    dyn_cost = round(minutes * settings.dynamic_stt_rate_usd_per_min, 4)
    cr_std, dub_addon = estimate_credits(
        req.duration_seconds, "standard", req.enable_dubbing
    )
    cr_dyn, _ = estimate_credits(
        req.duration_seconds, "dynamic_batch", req.enable_dubbing
    )
    return CostEstimateResponse(
        duration_seconds=req.duration_seconds,
        duration_minutes=minutes,
        standard_stt_cost_usd=std_cost,
        dynamic_batch_stt_cost_usd=dyn_cost,
        credits_standard=cr_std,
        credits_dynamic_batch=cr_dyn,
        credits_dubbing_addon=dub_addon,
    )


@app.get("/api/public/demo")
def get_public_demo():
    store = get_store()
    demos = store.list_public_demo_jobs()
    if not demos:
        return {"demo": None, "demos": []}
    return {
        "demo": demos[0].model_dump(),
        "demos": [d.model_dump() for d in demos],
    }


@app.get("/api/me")
def get_me(user: AuthenticatedUser = Depends(get_current_user)):
    store = get_store()
    profile = store.get_user(user.uid) or user.profile
    jobs = store.list_jobs_for_user(user.uid)
    return {
        "user": profile.model_dump(),
        "jobs": [j.model_dump() for j in jobs],
    }


@app.post("/api/jobs/upload")
async def create_upload_job(
    file: UploadFile = File(...),
    title: str = Form(""),
    processing_mode: ProcessingMode = Form(ProcessingMode.standard),
    enable_dubbing: bool = Form(True),
    dub_voice: str = Form("Charon"),
    glossary: str = Form(""),
    user: AuthenticatedUser = Depends(get_current_user),
):
    allowed_ext = {".mp4", ".mov", ".mkv", ".webm"}
    ext = Path(file.filename or "sermon.mp4").suffix.lower()
    if ext not in allowed_ext:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported file format. Please upload .mp4, .mov, .mkv, or .webm.",
        )

    tmp_dir = tempfile.mkdtemp(prefix="ijambo_upload_")
    local_path = os.path.join(tmp_dir, f"upload{ext}")
    size_bytes = 0
    max_bytes = settings.max_upload_mb * 1024 * 1024

    with open(local_path, "wb") as out:
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            size_bytes += len(chunk)
            if size_bytes > max_bytes:
                out.close()
                os.remove(local_path)
                raise HTTPException(
                    status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    detail=f"File exceeds {settings.max_upload_mb} MB limit.",
                )
            out.write(chunk)

    duration = probe_media_duration(local_path)
    credits_needed, _ = estimate_credits(
        duration, processing_mode.value, enable_dubbing
    )

    store = get_store()
    job_id = uuid.uuid4().hex[:12]
    ok, balance = store.adjust_credits(
        uid=user.uid,
        delta=-credits_needed,
        reason="sermon_upload_job",
        meta={"job_id": job_id, "filename": file.filename, "duration": duration},
    )
    if not ok:
        os.remove(local_path)
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail=f"Not enough credits: needs {credits_needed} credits, you have {balance}. Upgrade your plan to continue.",
        )

    glossary_list = [g.strip() for g in glossary.split(",") if g.strip()]
    job = SermonJob(
        id=job_id,
        uid=user.uid,
        title=title.strip() or Path(file.filename or "Sermon").stem,
        filename=file.filename or "sermon.mp4",
        source_type="upload",
        duration_seconds=round(duration, 2),
        processing_mode=processing_mode,
        enable_dubbing=enable_dubbing,
        dub_voice=dub_voice,
        glossary=glossary_list,
        credits_charged=credits_needed,
        stage=JobStage.queued,
        progress=2,
        status_message="Upload complete — queued for processing...",
    )
    store.save_job(job)
    executor.submit(run_sermon_pipeline_sync, job_id, local_path)

    return {"job": job.model_dump(), "credits_remaining": balance}


@app.post("/api/jobs/google-drive")
def create_google_drive_job(
    req: GoogleDriveJobRequest,
    user: AuthenticatedUser = Depends(get_current_user),
):
    try:
        extract_google_drive_file_id(req.drive_url)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        )

    store = get_store()
    profile = store.get_user(user.uid) or user.profile
    if profile.credits_balance < 1:
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail="You have 0 credits remaining. Subscribe to a plan to process sermons.",
        )

    job_id = uuid.uuid4().hex[:12]
    job = SermonJob(
        id=job_id,
        uid=user.uid,
        title=(req.title or "Google Drive Sermon").strip(),
        filename="drive_sermon.mp4",
        source_type="google_drive",
        source_url=req.drive_url.strip(),
        processing_mode=req.processing_mode,
        enable_dubbing=req.enable_dubbing,
        dub_voice=req.dub_voice,
        glossary=[g.strip() for g in req.glossary if g.strip()],
        stage=JobStage.queued,
        progress=2,
        status_message="Queued for Google Drive import...",
    )
    store.save_job(job)
    executor.submit(
        run_sermon_pipeline_sync,
        job_id,
        None,
        req.clip_start_seconds,
        req.clip_end_seconds,
    )
    return {"job": job.model_dump()}


@app.get("/api/jobs")
def list_user_jobs(user: AuthenticatedUser = Depends(get_current_user)):
    jobs = get_store().list_jobs_for_user(user.uid)
    return {"jobs": [j.model_dump() for j in jobs]}


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str, user: AuthenticatedUser = Depends(get_current_user)):
    store = get_store()
    job = store.get_job(job_id)
    if not job or (job.uid != user.uid and not job.is_public_demo):
        raise HTTPException(status_code=404, detail="Job not found.")
    if not job.is_public_demo and is_iso_expired(job.expires_at):
        store.purge_expired_job(job)
        raise HTTPException(
            status_code=410,
            detail="This video expired after 24 hours and was automatically deleted to save storage.",
        )
    return {"job": job.model_dump()}


@app.get("/api/jobs/{job_id}/events")
async def stream_job_events(
    job_id: str, user: AuthenticatedUser = Depends(get_current_user)
):
    job = get_store().get_job(job_id)
    if not job or (job.uid != user.uid and not job.is_public_demo):
        raise HTTPException(status_code=404, detail="Job not found.")
    return StreamingResponse(
        broker.subscribe(job_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.patch("/api/jobs/{job_id}/cues")
def update_job_cues(
    job_id: str,
    req: UpdateCuesRequest,
    user: AuthenticatedUser = Depends(get_current_user),
):
    store = get_store()
    job = store.get_job(job_id)
    if not job or job.uid != user.uid:
        raise HTTPException(status_code=404, detail="Job not found.")

    normalized = normalize_cue_timings(req.cues)
    job.cues = normalized

    # Re-persist updated YouTube SRT files in storage
    base_prefix = (
        f"demos/{job.id}" if job.is_public_demo else f"users/{job.uid}/videos/{job.id}"
    )
    job.srt_rw_url = store.upload_text_file(
        serialize_srt(normalized, track="rw"), f"{base_prefix}/subtitles_rw.srt"
    )
    job.srt_en_url = store.upload_text_file(
        serialize_srt(normalized, track="en"), f"{base_prefix}/subtitles_en.srt"
    )
    store.save_job(job)
    return {"job": job.model_dump()}


@app.post("/api/jobs/{job_id}/cues/{cue_id}/retranslate", response_model=RetranslateCueResponse)
def retranslate_cue(
    job_id: str,
    cue_id: str,
    req: RetranslateCueRequest,
    user: AuthenticatedUser = Depends(get_current_user),
):
    store = get_store()
    job = store.get_job(job_id)
    if not job or job.uid != user.uid:
        raise HTTPException(status_code=404, detail="Job not found.")

    en_text = retranslate_single_cue(
        rw_text=req.rw_text,
        glossary=req.glossary or job.glossary,
        context_prev=req.context_prev,
        context_next=req.context_next,
    )

    for cue in job.cues:
        if cue.id == cue_id:
            cue.rw = req.rw_text
            cue.en = en_text
            break
    store.save_job(job)
    return RetranslateCueResponse(cue_id=cue_id, rw=req.rw_text, en=en_text)


@app.post("/api/jobs/{job_id}/dub")
def regenerate_dub(
    job_id: str,
    req: GenerateDubRequest,
    user: AuthenticatedUser = Depends(get_current_user),
):
    store = get_store()
    job = store.get_job(job_id)
    if not job or job.uid != user.uid:
        raise HTTPException(status_code=404, detail="Job not found.")
    if not job.cues:
        raise HTTPException(status_code=400, detail="No translated cues available to dub.")

    if not any(should_dub_cue(c) for c in job.cues):
        raise HTTPException(
            status_code=400,
            detail="No Kinyarwanda cues to dub — French and English segments stay in their original voice.",
        )

    work_dir = tempfile.mkdtemp(prefix=f"ijambo_redub_{job_id}_")
    try:
        out_mp3 = generate_synced_dub_track(
            cues=job.cues,
            total_video_duration=job.duration_seconds or max(c.end for c in job.cues),
            work_dir=work_dir,
            voice_name=req.voice_name,
        )
        if not out_mp3:
            raise HTTPException(status_code=500, detail="Failed to synthesize Ijambo Auto-Dub voiceover.")

        base_prefix = (
            f"demos/{job.id}" if job.is_public_demo else f"users/{job.uid}/videos/{job.id}"
        )
        storage_path = f"{base_prefix}/dub_en.mp3"
        job.dub_voice = req.voice_name
        job.dub_storage_path = storage_path
        job.dub_audio_url = store.upload_media_file(
            out_mp3, storage_path, content_type="audio/mpeg"
        )
        if job.stats:
            job.stats.dubbed_cues_count = sum(1 for c in job.cues if should_dub_cue(c))
        store.save_job(job)
        return {"job": job.model_dump()}
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


@app.get("/api/jobs/{job_id}/export/{lang}")
def export_srt(
    job_id: str,
    lang: str,
    user: AuthenticatedUser = Depends(get_current_user),
):
    if lang not in ("rw", "en"):
        raise HTTPException(status_code=400, detail="Language track must be 'rw' or 'en'.")
    job = get_store().get_job(job_id)
    if not job or (job.uid != user.uid and not job.is_public_demo):
        raise HTTPException(status_code=404, detail="Job not found.")

    srt_content = serialize_srt(job.cues, track=lang)
    stem = Path(job.filename or job.title or "sermon").stem
    safe_stem = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in stem)
    filename = f"{safe_stem}_{lang}.srt"

    return PlainTextResponse(
        content=srt_content,
        media_type="application/x-subrip; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _render_job_mp4_to_temp(
    job: SermonJob,
    include_dub: bool,
    on_progress: Optional[Callable[[int, str, str], None]] = None,
) -> tuple[str, str, str]:
    store = get_store()
    if not job.video_storage_path:
        raise HTTPException(status_code=404, detail="Video media file is no longer available.")

    work_dir = tempfile.mkdtemp(prefix=f"ijambo_export_{job.id}_")
    src_mp4 = os.path.join(work_dir, "source.mp4")
    if on_progress:
        on_progress(12, "downloading", "Fetching processed video from storage...")
    if not store.download_media_to_path(job.video_storage_path, src_mp4):
        shutil.rmtree(work_dir, ignore_errors=True)
        raise HTTPException(
            status_code=410,
            detail="Video file has expired or been removed from temporary 24-hour storage.",
        )

    dub_mp3: Optional[str] = None
    if include_dub and job.dub_storage_path:
        if on_progress:
            on_progress(18, "downloading_dub", "Fetching Ijambo Auto-Dub voiceover...")
        cand = os.path.join(work_dir, "dub_en.mp3")
        if store.download_media_to_path(job.dub_storage_path, cand):
            dub_mp3 = cand

    stem = Path(job.filename or job.title or "sermon").stem
    safe_stem = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in stem).strip("_") or "sermon"
    suffix = "autodub" if (include_dub and dub_mp3) else "original"
    out_filename = f"{safe_stem}_{suffix}.mp4"
    out_mp4 = os.path.join(work_dir, out_filename)

    if on_progress:
        on_progress(
            24,
            "rendering",
            "Mixing Ijambo Auto-Dub into YouTube-ready MP4..."
            if (include_dub and dub_mp3)
            else "Preparing YouTube-ready MP4...",
        )
    try:
        render_export_mp4(
            source_video_path=src_mp4,
            dub_mp3_path=dub_mp3,
            cues=job.cues,
            out_mp4_path=out_mp4,
            include_dub=bool(include_dub and dub_mp3),
        )
    except Exception as exc:
        shutil.rmtree(work_dir, ignore_errors=True)
        raise HTTPException(status_code=500, detail=f"Failed rendering export MP4: {exc}")

    return work_dir, out_mp4, out_filename


@app.get("/api/jobs/{job_id}/export-video")
def export_video_mp4(
    job_id: str,
    background_tasks: BackgroundTasks,
    include_dub: bool = Query(True),
    user: AuthenticatedUser = Depends(get_current_user),
):
    store = get_store()
    job = store.get_job(job_id)
    if not job or (job.uid != user.uid and not job.is_public_demo):
        raise HTTPException(status_code=404, detail="Job not found.")
    if not job.is_public_demo and is_iso_expired(job.expires_at):
        store.purge_expired_job(job)
        raise HTTPException(status_code=410, detail="Video expired after 24 hours.")

    work_dir, out_mp4, out_filename = _render_job_mp4_to_temp(job, include_dub=include_dub)
    background_tasks.add_task(shutil.rmtree, work_dir, True)
    return FileResponse(
        out_mp4,
        media_type="video/mp4",
        filename=out_filename,
        background=background_tasks,
    )


@app.get("/api/public/demo/export/{lang}")
def export_demo_srt(lang: str, job_id: Optional[str] = Query(None)):
    if lang not in ("rw", "en"):
        raise HTTPException(status_code=400, detail="Language track must be 'rw' or 'en'.")
    store = get_store()
    demo = None
    if job_id:
        cand = store.get_job(job_id)
        if cand and cand.is_public_demo:
            demo = cand
    if not demo:
        demo = store.get_public_demo_job()
    if not demo:
        raise HTTPException(status_code=404, detail="Demo sermon not found.")
    srt_content = serialize_srt(demo.cues, track=lang)
    stem = Path(demo.filename or "sermon_demo").stem
    filename = f"{stem}_{lang}.srt"
    return PlainTextResponse(
        content=srt_content,
        media_type="application/x-subrip; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/public/demo/export-video")
def export_demo_video(
    background_tasks: BackgroundTasks,
    job_id: Optional[str] = Query(None),
    include_dub: bool = Query(True),
):
    store = get_store()
    demo = None
    if job_id:
        cand = store.get_job(job_id)
        if cand and cand.is_public_demo:
            demo = cand
    if not demo:
        demo = store.get_public_demo_job()
    if not demo:
        raise HTTPException(status_code=404, detail="Demo sermon not found.")
    work_dir, out_mp4, out_filename = _render_job_mp4_to_temp(demo, include_dub=include_dub)
    background_tasks.add_task(shutil.rmtree, work_dir, True)
    return FileResponse(
        out_mp4,
        media_type="video/mp4",
        filename=out_filename,
        background=background_tasks,
    )


@app.delete("/api/jobs/{job_id}")
def delete_job(job_id: str, user: AuthenticatedUser = Depends(get_current_user)):
    store = get_store()
    job = store.get_job(job_id)
    if not job or job.uid != user.uid:
        raise HTTPException(status_code=404, detail="Job not found.")
    store.purge_expired_job(job)
    return {"deleted": True, "id": job_id}


# ---------------- Direct YouTube OAuth & Upload ----------------


@app.get("/api/youtube/status")
def youtube_status(user: AuthenticatedUser = Depends(get_current_user)):
    configured = is_youtube_oauth_configured()
    tok = get_store().get_youtube_tokens(user.uid)
    if not tok:
        return {
            "configured": configured,
            "connected": False,
            "channel_id": "",
            "channel_title": "",
            "thumbnail": "",
        }
    return {
        "configured": configured,
        "connected": True,
        "channel_id": tok.get("channel_id", ""),
        "channel_title": tok.get("channel_title", "Connected YouTube Channel"),
        "thumbnail": tok.get("thumbnail", ""),
    }


@app.get("/api/youtube/auth-url")
def youtube_auth_url(
    return_url: Optional[str] = Query(None),
    user: AuthenticatedUser = Depends(get_current_user),
):
    try:
        url = build_youtube_auth_url(
            uid=user.uid,
            return_url=return_url or settings.public_frontend_url,
        )
        return {"auth_url": url}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/youtube/callback")
def youtube_oauth_callback(
    code: Optional[str] = Query(None),
    state: Optional[str] = Query(None),
    error: Optional[str] = Query(None),
):
    fallback_ret = settings.public_frontend_url.rstrip("/")
    ret_base = fallback_ret
    try:
        state_data = verify_oauth_state(state or "")
        ret_base = (state_data.get("ret") or fallback_ret).split("?")[0].rstrip("/")
    except Exception as exc:
        if error:
            return RedirectResponse(f"{fallback_ret}/?{urlencode({'youtube': 'error', 'reason': error})}")
        return RedirectResponse(f"{fallback_ret}/?{urlencode({'youtube': 'error', 'reason': str(exc)})}")

    if error or not code:
        return RedirectResponse(
            f"{ret_base}/?{urlencode({'youtube': 'error', 'reason': error or 'missing_code'})}"
        )

    uid = state_data.get("uid")
    if not uid:
        return RedirectResponse(
            f"{ret_base}/?{urlencode({'youtube': 'error', 'reason': 'invalid_user'})}"
        )

    try:
        tokens = exchange_code_for_tokens(code)
        ch = fetch_channel_info(tokens["access_token"])
        tokens.update(ch)
        get_store().save_youtube_tokens(uid, tokens)
        return RedirectResponse(f"{ret_base}/?youtube=connected")
    except Exception as exc:
        logger.warning("YouTube OAuth callback failed: %s", exc)
        return RedirectResponse(
            f"{ret_base}/?{urlencode({'youtube': 'error', 'reason': str(exc)[:180]})}"
        )


@app.post("/api/youtube/disconnect")
def youtube_disconnect(user: AuthenticatedUser = Depends(get_current_user)):
    get_store().delete_youtube_tokens(user.uid)
    return {"disconnected": True}


def _prepare_youtube_upload_context(
    job_id: str,
    user: AuthenticatedUser,
) -> tuple[SermonJob, str]:
    if not is_youtube_oauth_configured():
        raise HTTPException(
            status_code=400,
            detail="YouTube direct upload is not configured on this server yet.",
        )
    store = get_store()
    job = store.get_job(job_id)
    if not job or (job.uid != user.uid and not job.is_public_demo):
        raise HTTPException(status_code=404, detail="Job not found.")
    if not job.is_public_demo and is_iso_expired(job.expires_at):
        store.purge_expired_job(job)
        raise HTTPException(status_code=410, detail="Video expired after 24 hours.")

    tok = store.get_youtube_tokens(user.uid)
    if not tok:
        raise HTTPException(
            status_code=401,
            detail="Please connect your YouTube account first.",
        )

    try:
        fresh_tok = refresh_access_token(tok)
        if fresh_tok != tok:
            store.save_youtube_tokens(user.uid, fresh_tok)
        access_token = fresh_tok["access_token"]
    except Exception as exc:
        raise HTTPException(status_code=401, detail=str(exc))

    return job, access_token


def _execute_youtube_upload(
    job: SermonJob,
    access_token: str,
    req: YouTubeUploadRequest,
    user: AuthenticatedUser,
    emit: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    def _progress(
        percent: int,
        stage: str,
        message: str,
        bytes_uploaded: Optional[int] = None,
        total_bytes: Optional[int] = None,
    ) -> None:
        if emit:
            evt: Dict[str, Any] = {
                "type": "progress",
                "percent": max(0, min(100, int(percent))),
                "stage": stage,
                "message": message,
            }
            if bytes_uploaded is not None and total_bytes is not None:
                evt["bytes_uploaded"] = bytes_uploaded
                evt["total_bytes"] = total_bytes
            emit(evt)

    _progress(6, "authenticating", "Verified YouTube channel authorization...")

    work_dir, out_mp4, _ = _render_job_mp4_to_temp(
        job,
        include_dub=req.include_dub,
        on_progress=lambda pct, stg, msg: _progress(pct, stg, msg),
    )
    store = get_store()
    try:
        file_size = os.path.getsize(out_mp4)
        total_mb = file_size / (1024 * 1024)
        _progress(
            32,
            "uploading_video",
            f"Starting YouTube upload ({total_mb:.1f} MB)...",
            bytes_uploaded=0,
            total_bytes=file_size,
        )

        def _on_yt_chunk(uploaded: int, total: int) -> None:
            frac = (uploaded / total) if total > 0 else 1.0
            pct = 32 + int(round(frac * 54))  # 32% -> 86%
            up_mb = uploaded / (1024 * 1024)
            tot_mb = total / (1024 * 1024)
            _progress(
                pct,
                "uploading_video",
                f"Uploading video to YouTube ({up_mb:.1f} / {tot_mb:.1f} MB)...",
                bytes_uploaded=uploaded,
                total_bytes=total,
            )

        upload_res = upload_video_to_youtube(
            access_token=access_token,
            video_path=out_mp4,
            title=req.title or job.title,
            description=req.description
            or f"{job.title}\n\nSubtitled & translated with Ijambo Studio (https://ijambo-studio.netlify.app).",
            privacy_status=req.privacy_status,
            tags=req.tags or ["Ijambo Studio", "Sermon", "Kinyarwanda", "Gospel"],
            on_progress=_on_yt_chunk,
        )
        video_id = upload_res["video_id"]
        captions_uploaded: List[str] = []
        caption_warnings: List[str] = []

        if req.should_upload_rw and job.cues:
            _progress(90, "uploading_captions", "Attaching Kinyarwanda (.SRT) subtitle track...")
            ok, info = upload_caption_to_youtube(
                access_token=access_token,
                video_id=video_id,
                language="rw",
                name="Kinyarwanda (Original)",
                srt_content=serialize_srt(job.cues, track="rw"),
            )
            if ok:
                captions_uploaded.append("rw")
            else:
                caption_warnings.append(f"rw: {info}")

        if req.should_upload_en and job.cues:
            _progress(95, "uploading_captions", "Attaching English (.SRT) subtitle track...")
            ok, info = upload_caption_to_youtube(
                access_token=access_token,
                video_id=video_id,
                language="en",
                name="English (Ijambo Studio)",
                srt_content=serialize_srt(job.cues, track="en"),
            )
            if ok:
                captions_uploaded.append("en")
            else:
                caption_warnings.append(f"en: {info}")

        if job.uid == user.uid:
            job.youtube_video_id = video_id
            job.youtube_url = upload_res["watch_url"]
            store.save_job(job)

        _progress(100, "done", "Upload complete!")
        return {
            **upload_res,
            "captions_uploaded": captions_uploaded,
            "caption_warnings": caption_warnings,
            "include_dub": req.include_dub,
            "job": job.model_dump(),
        }
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


@app.post("/api/jobs/{job_id}/upload-youtube")
def upload_job_to_youtube(
    job_id: str,
    req: YouTubeUploadRequest,
    user: AuthenticatedUser = Depends(get_current_user),
):
    job, access_token = _prepare_youtube_upload_context(job_id, user)
    try:
        return _execute_youtube_upload(job=job, access_token=access_token, req=req, user=user)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("YouTube upload failed for job %s", job_id)
        raise HTTPException(status_code=502, detail=f"YouTube upload failed: {exc}")


@app.post("/api/jobs/{job_id}/upload-youtube/stream")
async def upload_job_to_youtube_stream(
    job_id: str,
    req: YouTubeUploadRequest,
    user: AuthenticatedUser = Depends(get_current_user),
):
    job, access_token = _prepare_youtube_upload_context(job_id, user)
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[Optional[Dict[str, Any]]] = asyncio.Queue()

    def _emit(evt: Dict[str, Any]) -> None:
        loop.call_soon_threadsafe(queue.put_nowait, evt)

    def _worker() -> None:
        try:
            result = _execute_youtube_upload(
                job=job,
                access_token=access_token,
                req=req,
                user=user,
                emit=_emit,
            )
            _emit({"type": "done", "result": result})
        except HTTPException as exc:
            _emit({"type": "error", "detail": str(exc.detail)})
        except Exception as exc:
            logger.exception("YouTube streaming upload failed for job %s", job_id)
            _emit({"type": "error", "detail": f"YouTube upload failed: {exc}"})
        finally:
            loop.call_soon_threadsafe(queue.put_nowait, None)

    threading.Thread(target=_worker, daemon=True).start()

    async def _event_gen():
        while True:
            try:
                item = await asyncio.wait_for(queue.get(), timeout=12.0)
            except asyncio.TimeoutError:
                yield json.dumps({"type": "heartbeat"}) + "\n"
                continue
            if item is None:
                break
            yield json.dumps(item) + "\n"

    return StreamingResponse(
        _event_gen(),
        media_type="application/x-ndjson",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


# ---------------- Stripe Live Billing ----------------


@app.post("/api/billing/checkout")
def billing_checkout(
    req: CheckoutRequest, user: AuthenticatedUser = Depends(get_current_user)
):
    store = get_store()
    profile = store.get_user(user.uid) or user.profile
    try:
        return create_checkout_session(
            user=profile,
            plan_id=req.plan_id,
            success_url=req.success_url,
            cancel_url=req.cancel_url,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/billing/portal")
def billing_portal(user: AuthenticatedUser = Depends(get_current_user)):
    store = get_store()
    profile = store.get_user(user.uid) or user.profile
    try:
        return create_billing_portal_session(user=profile)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/billing/webhook")
async def stripe_webhook(request: Request):
    payload = await request.body()
    sig = request.headers.get("stripe-signature", "")
    try:
        return handle_stripe_webhook(payload, sig)
    except Exception as exc:
        logger.warning("Stripe webhook error: %s", exc)
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/local-media/{subpath:path}")
def serve_local_media(subpath: str):
    media_root = Path(settings.local_data_dir) / "media"
    target = (media_root / subpath).resolve()
    if not str(target).startswith(str(media_root.resolve())) or not target.exists():
        raise HTTPException(status_code=404, detail="Media file not found.")
    return FileResponse(str(target))
