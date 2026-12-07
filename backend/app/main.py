from __future__ import annotations

import logging
import os
import tempfile
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import List, Optional

from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    HTTPException,
    Request,
    UploadFile,
    status,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse, StreamingResponse

from .auth import AuthenticatedUser, get_current_user
from .billing import (
    create_billing_portal_session,
    create_checkout_session,
    get_plan_catalog,
    handle_stripe_webhook,
)
from .config import get_settings
from .dubbing import AVAILABLE_GEMINI_VOICES, generate_synced_dub_track
from .firebase_store import get_store
from .llm import retranslate_single_cue
from .media import probe_media_duration
from .models import (
    CheckoutRequest,
    CostEstimateRequest,
    CostEstimateResponse,
    GenerateDubRequest,
    JobStage,
    ProcessingMode,
    RetranslateCueRequest,
    RetranslateCueResponse,
    SermonJob,
    UpdateCuesRequest,
    YoutubeJobRequest,
)
from .pipeline import broker, run_sermon_pipeline_sync
from .srt import estimate_credits, normalize_cue_timings, serialize_srt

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
    demo = store.get_public_demo_job()
    if not demo:
        return {"demo": None}
    return {"demo": demo.model_dump()}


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


@app.post("/api/jobs/youtube")
def create_youtube_job(
    req: YoutubeJobRequest,
    user: AuthenticatedUser = Depends(get_current_user),
):
    if "youtube.com" not in req.youtube_url and "youtu.be" not in req.youtube_url:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please provide a valid YouTube video URL.",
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
        title=(req.title or "YouTube Sermon").strip(),
        filename="youtube_sermon.mp4",
        source_type="youtube",
        source_url=req.youtube_url.strip(),
        processing_mode=req.processing_mode,
        enable_dubbing=req.enable_dubbing,
        dub_voice=req.dub_voice,
        glossary=[g.strip() for g in req.glossary if g.strip()],
        stage=JobStage.queued,
        progress=2,
        status_message="Queued for YouTube import...",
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
    job = get_store().get_job(job_id)
    if not job or (job.uid != user.uid and not job.is_public_demo):
        raise HTTPException(status_code=404, detail="Job not found.")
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

    # Re-persist updated YouTube SRT files in Firebase Storage
    base_prefix = f"users/{job.uid}/videos/{job.id}"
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

    work_dir = tempfile.mkdtemp(prefix=f"ijambo_redub_{job_id}_")
    try:
        out_mp3 = generate_synced_dub_track(
            cues=job.cues,
            total_video_duration=job.duration_seconds or max(c.end for c in job.cues),
            work_dir=work_dir,
            voice_name=req.voice_name,
        )
        if not out_mp3:
            raise HTTPException(status_code=500, detail="Failed to synthesize Gemini voiceover.")

        storage_path = f"users/{job.uid}/videos/{job.id}/dub_en.mp3"
        job.dub_voice = req.voice_name
        job.dub_storage_path = storage_path
        job.dub_audio_url = store.upload_media_file(
            out_mp3, storage_path, content_type="audio/mpeg"
        )
        store.save_job(job)
        return {"job": job.model_dump()}
    finally:
        import shutil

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


@app.get("/api/public/demo/export/{lang}")
def export_demo_srt(lang: str):
    if lang not in ("rw", "en"):
        raise HTTPException(status_code=400, detail="Language track must be 'rw' or 'en'.")
    demo = get_store().get_public_demo_job()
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


@app.delete("/api/jobs/{job_id}")
def delete_job(job_id: str, user: AuthenticatedUser = Depends(get_current_user)):
    store = get_store()
    job = store.get_job(job_id)
    if not job or job.uid != user.uid:
        raise HTTPException(status_code=404, detail="Job not found.")
    store.delete_job(job_id)
    return {"deleted": True, "id": job_id}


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
