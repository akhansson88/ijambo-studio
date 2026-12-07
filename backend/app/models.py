from __future__ import annotations

from enum import Enum
from typing import Dict, List, Optional

from pydantic import BaseModel, Field


class ProcessingMode(str, Enum):
    standard = "standard"
    dynamic_batch = "dynamic_batch"


class JobStage(str, Enum):
    queued = "queued"
    audio_prep = "audio_prep"
    uploading_gcs = "uploading_gcs"
    transcribing = "transcribing"
    cleaning_translating = "cleaning_translating"
    generating_dub = "generating_dub"
    saving_firebase = "saving_firebase"
    ready = "ready"
    failed = "failed"


class SubtitleCue(BaseModel):
    id: str
    index: int
    start: float = Field(..., ge=0.0, description="Start time in seconds")
    end: float = Field(..., gt=0.0, description="End time in seconds")
    rw: str = ""
    en: str = ""
    detected_language: str = "rw-RW"
    confidence: Optional[float] = None
    dub_segment_url: Optional[str] = None


class SpeechStats(BaseModel):
    total_video_seconds: float = 0.0
    speech_seconds_detected: float = 0.0
    music_or_silence_trimmed_seconds: float = 0.0
    non_kinyarwanda_segments_dropped: int = 0
    kinyarwanda_cues_kept: int = 0
    french_cues_kept: int = 0
    english_cues_kept: int = 0
    dubbed_cues_count: int = 0
    estimated_stt_cost_usd: float = 0.0


class SermonJob(BaseModel):
    id: str
    uid: str
    title: str
    filename: str
    source_type: str = "upload"  # "upload" | "google_drive"
    source_url: Optional[str] = None
    duration_seconds: float = 0.0
    processing_mode: ProcessingMode = ProcessingMode.standard
    enable_dubbing: bool = True
    dub_voice: str = "Charon"
    glossary: List[str] = Field(default_factory=list)
    credits_charged: int = 0
    stage: JobStage = JobStage.queued
    progress: int = 0
    status_message: str = "Queued for processing"
    error: Optional[str] = None
    video_url: Optional[str] = None
    video_storage_path: Optional[str] = None
    srt_rw_url: Optional[str] = None
    srt_en_url: Optional[str] = None
    dub_audio_url: Optional[str] = None
    dub_storage_path: Optional[str] = None
    cues: List[SubtitleCue] = Field(default_factory=list)
    stats: SpeechStats = Field(default_factory=SpeechStats)
    is_public_demo: bool = False
    expires_at: Optional[str] = None
    youtube_video_id: Optional[str] = None
    youtube_url: Optional[str] = None
    created_at: str = ""
    updated_at: str = ""


class CostEstimateRequest(BaseModel):
    duration_seconds: float = Field(..., gt=0)
    enable_dubbing: bool = True


class CostEstimateResponse(BaseModel):
    duration_seconds: float
    duration_minutes: float
    standard_stt_cost_usd: float
    dynamic_batch_stt_cost_usd: float
    credits_standard: int
    credits_dynamic_batch: int
    credits_dubbing_addon: int


class UpdateCuesRequest(BaseModel):
    cues: List[SubtitleCue]


class RetranslateCueRequest(BaseModel):
    rw_text: str
    glossary: List[str] = Field(default_factory=list)
    context_prev: str = ""
    context_next: str = ""


class RetranslateCueResponse(BaseModel):
    cue_id: str
    rw: str
    en: str


class GenerateDubRequest(BaseModel):
    voice_name: str = "Charon"


class GoogleDriveJobRequest(BaseModel):
    drive_url: str
    title: Optional[str] = None
    processing_mode: ProcessingMode = ProcessingMode.standard
    enable_dubbing: bool = True
    dub_voice: str = "Charon"
    glossary: List[str] = Field(default_factory=list)
    clip_start_seconds: Optional[float] = None
    clip_end_seconds: Optional[float] = None


class PlanTier(BaseModel):
    id: str
    name: str
    price_usd_monthly: int
    monthly_credits: int
    stripe_price_id: str = ""
    approx_sermon_hours: str
    popular: bool = False
    features: Dict[str, List[str]] = Field(default_factory=dict)


class UserProfile(BaseModel):
    uid: str
    email: str
    display_name: str = ""
    plan: str = "free"
    credits_balance: int = 5
    monthly_credit_allowance: int = 5
    stripe_customer_id: Optional[str] = None
    stripe_subscription_id: Optional[str] = None
    subscription_status: str = "free"
    current_period_end: Optional[str] = None
    created_at: str = ""


class CheckoutRequest(BaseModel):
    plan_id: str
    success_url: Optional[str] = None
    cancel_url: Optional[str] = None


class YouTubeUploadRequest(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    privacy_status: str = "unlisted"  # "private" | "unlisted" | "public"
    include_dub: bool = True
    upload_rw_captions: Optional[bool] = None
    upload_en_captions: Optional[bool] = None
    upload_rw_subtitles: Optional[bool] = None
    upload_en_subtitles: Optional[bool] = None
    tags: Optional[List[str]] = None

    @property
    def should_upload_rw(self) -> bool:
        if self.upload_rw_captions is not None:
            return self.upload_rw_captions
        if self.upload_rw_subtitles is not None:
            return self.upload_rw_subtitles
        return True

    @property
    def should_upload_en(self) -> bool:
        if self.upload_en_captions is not None:
            return self.upload_en_captions
        if self.upload_en_subtitles is not None:
            return self.upload_en_subtitles
        return True
