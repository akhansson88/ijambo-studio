export type Language = "en" | "rw" | "fr";

export type ProcessingMode = "standard" | "dynamic_batch";

export type JobStage =
  | "queued"
  | "audio_prep"
  | "uploading_gcs"
  | "transcribing"
  | "cleaning_translating"
  | "generating_dub"
  | "saving_firebase"
  | "ready"
  | "failed";

export interface SubtitleCue {
  id: string;
  index: number;
  start: number;
  end: number;
  rw: string;
  en: string;
  detected_language?: string;
  confidence?: number | null;
  dub_segment_url?: string | null;
}

export interface SpeechStats {
  total_video_seconds: number;
  speech_seconds_detected: number;
  music_or_silence_trimmed_seconds: number;
  non_kinyarwanda_segments_dropped: number;
  kinyarwanda_cues_kept: number;
  french_cues_kept?: number;
  english_cues_kept?: number;
  dubbed_cues_count?: number;
  estimated_stt_cost_usd: number;
}

export interface SermonJob {
  id: string;
  uid: string;
  title: string;
  filename: string;
  source_type: string;
  source_url?: string | null;
  duration_seconds: number;
  processing_mode: ProcessingMode;
  enable_dubbing: boolean;
  dub_voice: string;
  glossary: string[];
  credits_charged: number;
  stage: JobStage;
  progress: number;
  status_message: string;
  error?: string | null;
  video_url?: string | null;
  srt_rw_url?: string | null;
  srt_en_url?: string | null;
  dub_audio_url?: string | null;
  cues: SubtitleCue[];
  stats: SpeechStats;
  is_public_demo?: boolean;
  expires_at?: string | null;
  youtube_video_id?: string | null;
  youtube_url?: string | null;
  created_at: string;
  updated_at: string;
}

export interface YouTubeStatus {
  configured: boolean;
  connected: boolean;
  channel_id: string;
  channel_title: string;
  thumbnail: string;
}

export interface YouTubeUploadPayload {
  title: string;
  description: string;
  privacy_status: "private" | "unlisted" | "public";
  include_dub: boolean;
  upload_rw_captions: boolean;
  upload_en_captions: boolean;
  tags?: string[];
}

export interface YouTubeUploadProgress {
  percent: number;
  stage: string;
  message: string;
  bytes_uploaded?: number;
  total_bytes?: number;
}

export interface YouTubeUploadResult {
  video_id: string;
  watch_url: string;
  studio_url: string;
  privacy_status?: string;
  requested_privacy_status?: string;
  captions_uploaded: string[];
  caption_warnings: string[];
  include_dub: boolean;
  job: SermonJob;
}

export interface UserProfile {
  uid: string;
  email: string;
  display_name: string;
  plan: "free" | "starter" | "ministry" | "broadcast" | string;
  credits_balance: number;
  monthly_credit_allowance: number;
  stripe_customer_id?: string | null;
  stripe_subscription_id?: string | null;
  subscription_status: string;
  current_period_end?: string | null;
  created_at: string;
}

export interface PlanTier {
  id: string;
  name: string;
  price_usd_monthly: number;
  monthly_credits: number;
  stripe_price_id: string;
  approx_sermon_hours: string;
  popular: boolean;
  features: Record<Language, string[]>;
}

export interface GeminiVoice {
  id: string;
  label: string;
  gender: string;
}

export interface CostEstimate {
  duration_seconds: number;
  duration_minutes: number;
  standard_stt_cost_usd: number;
  dynamic_batch_stt_cost_usd: number;
  credits_standard: number;
  credits_dynamic_batch: number;
  credits_dubbing_addon: number;
}
