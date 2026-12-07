"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  Download,
  ExternalLink,
  Film,
  Headphones,
  Info,
  Link2,
  Loader2,
  Mic,
  RefreshCw,
  Save,
  Sparkles,
  Trash2,
  Unlink,
  Upload,
  Volume2,
  VolumeX,
  Youtube,
} from "lucide-react";
import {
  disconnectYouTubeApi,
  downloadExportVideo,
  downloadSrtTrack,
  fetchYouTubeAuthUrl,
  fetchYouTubeStatus,
  regenerateDubApi,
  retranslateCueApi,
  saveJobCues,
  uploadJobToYouTubeStreamApi,
} from "@/lib/api";
import type {
  GeminiVoice,
  SermonJob,
  SubtitleCue,
  YouTubeStatus,
  YouTubeUploadProgress,
  YouTubeUploadResult,
} from "@/lib/types";
import { useAuth } from "./AuthContext";
import { useLanguage } from "./LanguageContext";

type SubtitleMode = "both" | "rw" | "en" | "off";

interface ReviewEditorProps {
  job: SermonJob;
  voices?: GeminiVoice[];
  readOnlyDemo?: boolean;
  onJobUpdated?: (job: SermonJob) => void;
}

function formatTimeShort(sec: number): string {
  const s = Math.max(0, sec);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const r = (s % 60).toFixed(2).padStart(5, "0");
  return h > 0 ? `${h}:${String(m).padStart(2, "0")}:${r}` : `${String(m).padStart(2, "0")}:${r}`;
}

function getLineOverflow(text: string): number {
  const lines = (text || "").split("\n");
  return Math.max(...lines.map((l) => l.length), 0);
}

function isKinyarwandaLang(lang?: string): boolean {
  const code = (lang || "rw-RW").trim().toLowerCase();
  return !code || code.startsWith("rw") || code.startsWith("rn") || code === "kin";
}

function getLangBadge(lang?: string): {
  short: string;
  label: string;
  cls: string;
  dubbed: boolean;
} {
  const code = (lang || "rw-RW").trim().toLowerCase();
  if (code.startsWith("fr")) {
    return {
      short: "FR",
      label: "French · Original Voice",
      cls: "border-violet-400/40 bg-violet-500/15 text-violet-200",
      dubbed: false,
    };
  }
  if (code.startsWith("en")) {
    return {
      short: "EN",
      label: "English · Original Voice",
      cls: "border-sky-400/40 bg-sky-500/15 text-sky-200",
      dubbed: false,
    };
  }
  return {
    short: "RW",
    label: "Kinyarwanda · Auto-Dub",
    cls: "border-gold-400/40 bg-gold-500/15 text-gold-200",
    dubbed: true,
  };
}

function formatExpiryRemaining(expiresAt?: string | null): string {
  if (!expiresAt) return "";
  const ms = new Date(expiresAt).getTime() - Date.now();
  if (Number.isNaN(ms)) return "";
  if (ms <= 0) return "Expiring shortly";
  const hrs = Math.floor(ms / 3_600_000);
  const mins = Math.floor((ms % 3_600_000) / 60_000);
  return `${hrs}h ${mins}m left before auto-delete`;
}

export function ReviewEditor({
  job,
  voices = [],
  readOnlyDemo = false,
  onJobUpdated,
}: ReviewEditorProps) {
  const { t } = useLanguage();
  const { idToken, getFreshIdToken } = useAuth();

  const videoRef = useRef<HTMLVideoElement | null>(null);
  const dubAudioRef = useRef<HTMLAudioElement | null>(null);

  const [cues, setCues] = useState<SubtitleCue[]>(job.cues || []);
  const [subMode, setSubMode] = useState<SubtitleMode>("both");
  const [dubEnabled, setDubEnabled] = useState<boolean>(Boolean(job.dub_audio_url));
  const [originalDuckVolume, setOriginalDuckVolume] = useState<number>(0.14);
  const [currentTime, setCurrentTime] = useState<number>(0);

  const [saving, setSaving] = useState(false);
  const [redubbing, setRedubbing] = useState(false);
  const [exportingMp4, setExportingMp4] = useState<"dub" | "orig" | null>(null);
  const [selectedVoice, setSelectedVoice] = useState(job.dub_voice || "Charon");
  const [retranslatingId, setRetranslatingId] = useState<string | null>(null);
  const [ytTipOpen, setYtTipOpen] = useState(false);
  const [toast, setToast] = useState<string>("");

  // Direct YouTube OAuth & Upload state
  const [ytStatus, setYtStatus] = useState<YouTubeStatus | null>(null);
  const [ytLoading, setYtLoading] = useState(false);
  const [ytUploading, setYtUploading] = useState(false);
  const [ytProgress, setYtProgress] = useState<YouTubeUploadProgress | null>(null);
  const [ytError, setYtError] = useState<string>("");
  const [ytTitle, setYtTitle] = useState(job.title || "Sermon Video");
  const [ytDescription, setYtDescription] = useState(
    `${job.title || "Sermon"}\n\nSubtitled & translated with Ijambo Studio (https://ijambo-studio.netlify.app).`
  );
  const [ytPrivacy, setYtPrivacy] = useState<"private" | "unlisted" | "public">("unlisted");
  const [ytIncludeDub, setYtIncludeDub] = useState<boolean>(Boolean(job.dub_audio_url));
  const [ytUploadRw, setYtUploadRw] = useState<boolean>(true);
  const [ytUploadEn, setYtUploadEn] = useState<boolean>(true);
  const [ytResult, setYtResult] = useState<YouTubeUploadResult | null>(null);

  useEffect(() => {
    setCues(job.cues || []);
    setSelectedVoice(job.dub_voice || "Charon");
    setDubEnabled(Boolean(job.dub_audio_url));
    setYtIncludeDub(Boolean(job.dub_audio_url));
  }, [job.id, job.cues, job.dub_audio_url, job.dub_voice]);

  useEffect(() => {
    setYtTitle(job.title || "Sermon Video");
    setYtDescription(
      `${job.title || "Sermon"}\n\nSubtitled & translated with Ijambo Studio (https://ijambo-studio.netlify.app).`
    );
    setYtResult(null);
    setYtError("");
    setYtProgress(null);
  }, [job.id, job.title]);

  useEffect(() => {
    if (!idToken || readOnlyDemo) return;
    setYtLoading(true);
    void fetchYouTubeStatus(idToken)
      .then((st) => setYtStatus(st))
      .catch(() => {})
      .finally(() => setYtLoading(false));
  }, [idToken, readOnlyDemo]);

  // Synchronize Ijambo Auto-Dub Audio Track with the HTML5 Video Player
  // Dynamically ducks original volume ONLY during Kinyarwanda cues; French & English keep 100% original voice!
  useEffect(() => {
    const vid = videoRef.current;
    const dub = dubAudioRef.current;
    if (!vid) return;

    const isTimeInDubbedRwSpan = (tSec: number): boolean => {
      return cues.some(
        (c) => isKinyarwandaLang(c.detected_language) && tSec >= c.start - 0.18 && tSec <= c.end + 0.18
      );
    };

    const applyVolumes = (tSec = vid.currentTime) => {
      if (dubEnabled && job.dub_audio_url && dub) {
        vid.volume = isTimeInDubbedRwSpan(tSec) ? originalDuckVolume : 1.0;
        dub.muted = false;
        dub.volume = 1.0;
      } else {
        vid.volume = 1.0;
        if (dub) {
          dub.muted = true;
        }
      }
    };

    applyVolumes();

    const syncTime = () => {
      const tSec = vid.currentTime;
      setCurrentTime(tSec);
      applyVolumes(tSec);
      if (dub && job.dub_audio_url) {
        if (Math.abs(dub.currentTime - tSec) > 0.18) {
          dub.currentTime = tSec;
        }
        if (dubEnabled && !vid.paused && dub.paused) {
          void dub.play().catch(() => {});
        }
      }
    };

    const handlePlay = () => {
      applyVolumes(vid.currentTime);
      if (dub && dubEnabled && job.dub_audio_url) {
        dub.currentTime = vid.currentTime;
        dub.playbackRate = vid.playbackRate;
        void dub.play().catch(() => {});
      }
    };

    const handlePause = () => {
      if (dub && !dub.paused) dub.pause();
    };

    const handleSeeked = () => {
      applyVolumes(vid.currentTime);
      if (dub && job.dub_audio_url) {
        dub.currentTime = vid.currentTime;
      }
    };

    const handleRateChange = () => {
      if (dub) dub.playbackRate = vid.playbackRate;
    };

    vid.addEventListener("timeupdate", syncTime);
    vid.addEventListener("play", handlePlay);
    vid.addEventListener("pause", handlePause);
    vid.addEventListener("seeked", handleSeeked);
    vid.addEventListener("ratechange", handleRateChange);

    if (dub) {
      if (dubEnabled && !vid.paused && job.dub_audio_url) {
        dub.currentTime = vid.currentTime;
        void dub.play().catch(() => {});
      } else if (!dubEnabled && !dub.paused) {
        dub.pause();
      }
    }

    return () => {
      vid.removeEventListener("timeupdate", syncTime);
      vid.removeEventListener("play", handlePlay);
      vid.removeEventListener("pause", handlePause);
      vid.removeEventListener("seeked", handleSeeked);
      vid.removeEventListener("ratechange", handleRateChange);
    };
  }, [dubEnabled, originalDuckVolume, job.dub_audio_url, cues]);

  const activeCue = useMemo(
    () => cues.find((c) => currentTime >= c.start && currentTime <= c.end) || null,
    [cues, currentTime]
  );

  const seekTo = (timeSec: number) => {
    if (!videoRef.current) return;
    videoRef.current.currentTime = Math.max(0, timeSec);
    if (dubAudioRef.current && job.dub_audio_url) {
      dubAudioRef.current.currentTime = Math.max(0, timeSec);
    }
    void videoRef.current.play().catch(() => {});
  };

  const updateCueField = (
    cueId: string,
    field: "start" | "end" | "rw" | "en",
    value: string | number
  ) => {
    setCues((prev) =>
      prev.map((c) => (c.id === cueId ? { ...c, [field]: value } : c))
    );
  };

  const deleteCue = (cueId: string) => {
    setCues((prev) =>
      prev
        .filter((c) => c.id !== cueId)
        .map((c, idx) => ({ ...c, index: idx + 1 }))
    );
  };

  const handleSave = async () => {
    if (!idToken || readOnlyDemo) return;
    setSaving(true);
    setToast("");
    try {
      const res = await saveJobCues(idToken, job.id, cues);
      setCues(res.job.cues);
      onJobUpdated?.(res.job);
      setToast("Saved updated subtitles & YouTube .SRT tracks.");
    } catch (err) {
      setToast(err instanceof Error ? err.message : "Failed saving edits.");
    } finally {
      setSaving(false);
    }
  };

  const handleDownloadMp4 = async (includeDub: boolean) => {
    setExportingMp4(includeDub ? "dub" : "orig");
    setToast("");
    try {
      await downloadExportVideo(
        job.id,
        includeDub,
        stem,
        idToken,
        readOnlyDemo || Boolean(job.is_public_demo)
      );
      setToast(
        includeDub
          ? "Downloaded MP4 with Ijambo Auto-Dub (French & English kept in original voice)."
          : "Downloaded original-audio MP4 video."
      );
    } catch (err) {
      setToast(err instanceof Error ? err.message : "MP4 download failed.");
    } finally {
      setExportingMp4(null);
    }
  };

  const handleConnectYouTube = async () => {
    if (!idToken) return;
    setToast("");
    try {
      const { auth_url } = await fetchYouTubeAuthUrl(idToken, window.location.origin);
      window.location.href = auth_url;
    } catch (err) {
      setToast(err instanceof Error ? err.message : "Could not start YouTube sign-in.");
    }
  };

  const handleDisconnectYouTube = async () => {
    if (!idToken) return;
    await disconnectYouTubeApi(idToken);
    setYtStatus((prev) =>
      prev
        ? { ...prev, connected: false, channel_id: "", channel_title: "", thumbnail: "" }
        : null
    );
    setToast("Disconnected YouTube channel.");
  };

  const handleUploadYouTube = async () => {
    if (readOnlyDemo) return;
    const token = await getFreshIdToken();
    if (!token) {
      setYtError("Please sign in again before uploading to YouTube.");
      return;
    }
    setYtUploading(true);
    setYtError("");
    setYtResult(null);
    setYtProgress({
      percent: 3,
      stage: "starting",
      message: "Preparing video for YouTube upload...",
    });
    setToast("");
    try {
      const res = await uploadJobToYouTubeStreamApi(
        token,
        job.id,
        {
          title: ytTitle.trim() || job.title,
          description: ytDescription.trim(),
          privacy_status: ytPrivacy,
          include_dub: ytIncludeDub && Boolean(job.dub_audio_url),
          upload_rw_captions: ytUploadRw,
          upload_en_captions: ytUploadEn,
        },
        (progress) => {
          setYtProgress(progress);
        }
      );
      setYtProgress({
        percent: 100,
        stage: "done",
        message: "Upload complete!",
      });
      setYtResult(res);
      if (res.job) onJobUpdated?.(res.job);
      setToast(
        `Uploaded to YouTube (${res.watch_url}) with ${res.captions_uploaded.join(" + ") || "video"}!`
      );
    } catch (err) {
      const msg = err instanceof Error ? err.message : "YouTube upload failed.";
      setYtError(msg);
      setToast(msg);
    } finally {
      setYtUploading(false);
    }
  };

  const handleRetranslate = async (cue: SubtitleCue, idx: number) => {
    if (!idToken || readOnlyDemo) return;
    setRetranslatingId(cue.id);
    try {
      const prevRw = idx > 0 ? cues[idx - 1].rw : "";
      const nextRw = idx + 1 < cues.length ? cues[idx + 1].rw : "";
      const res = await retranslateCueApi(
        idToken,
        job.id,
        cue.id,
        cue.rw,
        job.glossary,
        prevRw,
        nextRw
      );
      updateCueField(cue.id, "en", res.en);
      setToast(`Re-translated cue #${cue.index} to English.`);
    } catch (err) {
      setToast(err instanceof Error ? err.message : "Re-translation failed.");
    } finally {
      setRetranslatingId(null);
    }
  };

  const handleRegenerateDub = async () => {
    if (!idToken || readOnlyDemo) return;
    setRedubbing(true);
    setToast("");
    try {
      await saveJobCues(idToken, job.id, cues);
      const res = await regenerateDubApi(idToken, job.id, selectedVoice);
      onJobUpdated?.(res.job);
      setDubEnabled(true);
      setToast(`Ijambo Auto-Dub regenerated with ${selectedVoice} and saved.`);
    } catch (err) {
      setToast(err instanceof Error ? err.message : "Failed regenerating Ijambo Auto-Dub.");
    } finally {
      setRedubbing(false);
    }
  };

  const stem = (job.filename || job.title || "sermon").replace(/\.[^.]+$/, "");

  const voiceList =
    voices.length > 0
      ? voices
      : [
          { id: "Charon", label: "Charon (Warm Male)", gender: "male" },
          { id: "Fenrir", label: "Fenrir (Preacher Male)", gender: "male" },
          { id: "Kore", label: "Kore (Clear Female)", gender: "female" },
          { id: "Aoede", label: "Aoede (Narrator Female)", gender: "female" },
          { id: "Puck", label: "Puck (Dynamic Male)", gender: "male" },
        ];

  const langCounts = useMemo(() => {
    let rw = 0;
    let fr = 0;
    let en = 0;
    for (const c of cues) {
      const code = (c.detected_language || "rw-RW").toLowerCase();
      if (code.startsWith("fr")) fr += 1;
      else if (code.startsWith("en")) en += 1;
      else rw += 1;
    }
    return { rw, fr, en };
  }, [cues]);

  const expiryText = !job.is_public_demo ? formatExpiryRemaining(job.expires_at) : "";

  return (
    <div className="space-y-6">
      {/* 24-Hour Temporary Storage Banner for Member Jobs */}
      {!readOnlyDemo && !job.is_public_demo && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-amber-400/30 bg-amber-500/10 px-4 py-3 text-xs text-amber-100">
          <div className="flex items-center gap-2">
            <Clock className="h-4 w-4 shrink-0 text-amber-300" />
            <span>
              <strong>24-Hour Download Window:</strong> To keep hosting affordable, your video &amp; dub files auto-delete 24 hours after processing. Download your MP4 &amp; .SRT files or upload directly to YouTube before expiry.
            </span>
          </div>
          {expiryText && (
            <span className="rounded-full border border-amber-400/40 bg-obsidian-950/70 px-3 py-1 font-mono text-[11px] font-bold text-amber-300">
              {expiryText}
            </span>
          )}
        </div>
      )}

      {/* Top Player + Controls */}
      <div className="grid gap-6 lg:grid-cols-12">
        {/* Video Player with Live Subtitle Overlay & Ijambo Auto-Dub */}
        <div className="lg:col-span-7 space-y-4">
          <div className="relative overflow-hidden rounded-3xl border border-gold-500/30 bg-black shadow-2xl">
            {job.video_url ? (
              <video
                ref={videoRef}
                src={job.video_url}
                controls
                playsInline
                crossOrigin="anonymous"
                className="aspect-video w-full bg-black object-contain"
              />
            ) : (
              <div className="flex aspect-video items-center justify-center bg-obsidian-950 text-sm text-slate-400">
                Video stream unavailable
              </div>
            )}

            {/* Hidden synchronized Ijambo Auto-Dub audio track (RW cues only; FR/EN kept original) */}
            {job.dub_audio_url && (
              <audio
                ref={dubAudioRef}
                src={job.dub_audio_url}
                preload="auto"
                crossOrigin="anonymous"
              />
            )}

            {/* Live language indicator when speaker speaks French or English */}
            {activeCue && !isKinyarwandaLang(activeCue.detected_language) && (
              <div className="pointer-events-none absolute top-3 right-3 rounded-full border border-violet-400/50 bg-obsidian-950/85 px-3 py-1 text-[11px] font-bold text-violet-200 backdrop-blur-sm">
                {getLangBadge(activeCue.detected_language).label} (Not Dubbed)
              </div>
            )}

            {/* Live Subtitle Preview Overlay */}
            {subMode !== "off" && activeCue && (
              <div className="pointer-events-none absolute bottom-14 left-4 right-4 flex flex-col items-center gap-1.5 text-center">
                {(subMode === "rw" || subMode === "both") && activeCue.rw && (
                  <div className="max-w-2xl rounded-xl bg-black/80 px-4 py-1.5 text-sm sm:text-base font-semibold text-gold-300 shadow-lg backdrop-blur-sm whitespace-pre-line">
                    {activeCue.rw}
                  </div>
                )}
                {(subMode === "en" || subMode === "both") &&
                  activeCue.en &&
                  (subMode === "en" || activeCue.en.trim() !== activeCue.rw.trim()) && (
                    <div className="max-w-2xl rounded-xl bg-obsidian-950/90 border border-white/15 px-4 py-1.5 text-sm sm:text-base font-bold text-white shadow-lg backdrop-blur-sm whitespace-pre-line">
                      {activeCue.en}
                    </div>
                  )}
              </div>
            )}
          </div>

          {/* Player Bar: Ijambo Auto-Dub Toggle + Subtitle Track Switcher */}
          <div className="rounded-2xl border border-white/10 bg-obsidian-900/90 p-4 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              {/* Auto-Dubbing Master Switch */}
              <div className="flex flex-wrap items-center gap-3">
                <button
                  type="button"
                  disabled={!job.dub_audio_url}
                  onClick={() => setDubEnabled((v) => !v)}
                  className={`inline-flex items-center gap-2 rounded-xl px-4 py-2.5 text-xs sm:text-sm font-extrabold transition ${
                    !job.dub_audio_url
                      ? "border border-white/10 bg-obsidian-950 text-slate-500 cursor-not-allowed"
                      : dubEnabled
                      ? "bg-gradient-to-r from-gold-400 to-gold-600 text-obsidian-950 shadow-lg shadow-gold-500/25"
                      : "border border-gold-500/40 bg-obsidian-950 text-gold-300 hover:bg-gold-500/10"
                  }`}
                >
                  {dubEnabled && job.dub_audio_url ? (
                    <Headphones className="h-4 w-4" />
                  ) : (
                    <VolumeX className="h-4 w-4" />
                  )}
                  <span>
                    {dubEnabled && job.dub_audio_url
                      ? t("editor_dub_on")
                      : t("editor_dub_off")}
                  </span>
                </button>

                {dubEnabled && job.dub_audio_url && (
                  <div className="flex items-center gap-2 text-xs text-slate-300">
                    <Volume2 className="h-3.5 w-3.5 text-gold-400" />
                    <span>{t("editor_ducking")}:</span>
                    <input
                      type="range"
                      min={0}
                      max={0.45}
                      step={0.03}
                      value={originalDuckVolume}
                      onChange={(e) => setOriginalDuckVolume(Number(e.target.value))}
                      className="w-20 accent-amber-400"
                    />
                    <span className="font-mono text-[11px] text-gold-300">
                      {Math.round(originalDuckVolume * 100)}%
                    </span>
                  </div>
                )}
              </div>

              {/* Subtitle Overlay Toggle */}
              <div className="flex items-center gap-1.5 rounded-xl border border-white/10 bg-obsidian-950 p-1">
                {(["both", "rw", "en", "off"] as SubtitleMode[]).map((m) => (
                  <button
                    key={m}
                    type="button"
                    onClick={() => setSubMode(m)}
                    className={`rounded-lg px-2.5 py-1.5 text-xs font-bold uppercase transition ${
                      subMode === m
                        ? "bg-gold-500 text-obsidian-950"
                        : "text-slate-300 hover:text-white"
                    }`}
                  >
                    {m === "both" ? "Both" : m === "rw" ? "RW" : m === "en" ? "EN" : "Off"}
                  </button>
                ))}
              </div>
            </div>

            {/* Speech & Multilingual Filter Stats Strip */}
            <div className="grid grid-cols-2 gap-2.5 border-t border-white/10 pt-3 sm:grid-cols-4 text-xs">
              <div className="rounded-xl bg-obsidian-950/70 p-2.5">
                <div className="text-slate-400">Detected Speech Cues</div>
                <div className="mt-0.5 font-bold text-emerald-300">
                  {langCounts.rw} RW
                  {langCounts.fr > 0 ? ` · ${langCounts.fr} FR` : ""}
                  {langCounts.en > 0 ? ` · ${langCounts.en} EN` : ""}
                </div>
              </div>
              <div className="rounded-xl bg-obsidian-950/70 p-2.5">
                <div className="text-slate-400">Music / Silence Trimmed</div>
                <div className="mt-0.5 font-bold text-gold-300">
                  {Math.round(job.stats?.music_or_silence_trimmed_seconds || 0)}s
                </div>
              </div>
              <div className="rounded-xl bg-obsidian-950/70 p-2.5">
                <div className="text-slate-400">FR / EN Kept Original</div>
                <div className="mt-0.5 font-bold text-violet-300">
                  {langCounts.fr + langCounts.en} cues (never dubbed)
                </div>
              </div>
              <div className="rounded-xl bg-obsidian-950/70 p-2.5">
                <div className="text-slate-400">Ijambo Auto-Dub Voice</div>
                <div className="mt-0.5 font-bold text-white">
                  {job.dub_audio_url ? `${job.dub_voice || "Charon"} (RW only)` : "Off"}
                </div>
              </div>
            </div>
          </div>
        </div>

        {/* Right Panel: Download MP4 & .SRT + Direct YouTube Upload */}
        <div className="lg:col-span-5 space-y-4">
          <div className="rounded-3xl border border-white/10 bg-obsidian-900/90 p-5 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="font-display text-lg font-bold text-white">
                Download &amp; Publish to YouTube
              </h3>
              <span className="rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-[11px] font-bold text-emerald-300">
                UTF-8 · Zero Overlap
              </span>
            </div>

            {/* Download Video (.mp4) + Subtitle (.srt) Buttons */}
            <div className="grid gap-2">
              {job.dub_audio_url && (
                <button
                  type="button"
                  disabled={exportingMp4 !== null}
                  onClick={() => void handleDownloadMp4(true)}
                  className="flex items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-gold-400 to-gold-600 px-4 py-3 text-sm font-extrabold text-obsidian-950 shadow-lg shadow-gold-500/20 hover:brightness-110 transition disabled:opacity-60"
                >
                  {exportingMp4 === "dub" ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <Film className="h-4 w-4" />
                  )}
                  <span>
                    {exportingMp4 === "dub"
                      ? "Rendering Dubbed MP4..."
                      : "Download Video + Ijambo Auto-Dub (.mp4)"}
                  </span>
                </button>
              )}

              <button
                type="button"
                disabled={exportingMp4 !== null}
                onClick={() => void handleDownloadMp4(false)}
                className="flex items-center justify-center gap-2 rounded-xl border border-gold-400/50 bg-obsidian-800 px-4 py-2.5 text-xs font-bold text-white hover:bg-gold-500/15 transition disabled:opacity-60"
              >
                {exportingMp4 === "orig" ? (
                  <Loader2 className="h-4 w-4 animate-spin text-gold-400" />
                ) : (
                  <Download className="h-4 w-4 text-gold-400" />
                )}
                <span>
                  {exportingMp4 === "orig"
                    ? "Preparing Original MP4..."
                    : "Download Original Audio Video (.mp4)"}
                </span>
              </button>

              <div className="grid grid-cols-2 gap-2">
                <button
                  type="button"
                  onClick={() =>
                    void downloadSrtTrack(
                      job.id,
                      "rw",
                      stem,
                      idToken,
                      readOnlyDemo || Boolean(job.is_public_demo)
                    )
                  }
                  className="flex items-center justify-center gap-1.5 rounded-xl border border-white/15 bg-obsidian-950 px-3 py-2.5 text-xs font-bold text-gold-200 hover:border-gold-400/50 transition"
                >
                  <Download className="h-3.5 w-3.5 text-gold-400" />
                  <span>Original (.srt)</span>
                </button>

                <button
                  type="button"
                  onClick={() =>
                    void downloadSrtTrack(
                      job.id,
                      "en",
                      stem,
                      idToken,
                      readOnlyDemo || Boolean(job.is_public_demo)
                    )
                  }
                  className="flex items-center justify-center gap-1.5 rounded-xl border border-white/15 bg-obsidian-950 px-3 py-2.5 text-xs font-bold text-sky-200 hover:border-sky-400/50 transition"
                >
                  <Download className="h-3.5 w-3.5 text-sky-400" />
                  <span>English (.srt)</span>
                </button>
              </div>

              {job.dub_audio_url && (
                <a
                  href={job.dub_audio_url}
                  download={`${stem}_dub_en.mp3`}
                  target="_blank"
                  rel="noreferrer"
                  className="flex items-center justify-center gap-2 rounded-xl border border-white/10 bg-obsidian-950/60 px-4 py-2 text-[11px] font-semibold text-slate-300 hover:border-gold-400/40 hover:text-white transition"
                >
                  <Headphones className="h-3.5 w-3.5 text-gold-400" />
                  <span>{t("editor_dl_dub")}</span>
                </a>
              )}
            </div>

            {/* Direct YouTube Upload Section */}
            {!readOnlyDemo ? (
              <div className="rounded-2xl border border-red-500/25 bg-obsidian-950/80 p-4 space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <div className="inline-flex items-center gap-2 text-xs font-extrabold text-white">
                    <Youtube className="h-4 w-4 text-red-500" />
                    <span>Direct YouTube Upload</span>
                  </div>
                  {ytStatus?.connected && (
                    <button
                      type="button"
                      onClick={() => void handleDisconnectYouTube()}
                      className="inline-flex items-center gap-1 text-[11px] text-slate-400 hover:text-red-300"
                    >
                      <Unlink className="h-3 w-3" />
                      <span>Disconnect</span>
                    </button>
                  )}
                </div>

                {ytLoading ? (
                  <div className="flex items-center gap-2 text-xs text-slate-400">
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    <span>Checking YouTube connection...</span>
                  </div>
                ) : !ytStatus?.connected ? (
                  <div className="space-y-2.5">
                    <p className="text-[11px] leading-relaxed text-slate-300">
                      Connect your YouTube channel once to publish this video directly—with or without Ijambo Auto-Dub—and automatically attach your .SRT subtitle tracks.
                    </p>
                    <button
                      type="button"
                      onClick={() => void handleConnectYouTube()}
                      className="flex w-full items-center justify-center gap-2 rounded-xl bg-red-600 px-4 py-2.5 text-xs font-extrabold text-white hover:bg-red-500 transition"
                    >
                      <Link2 className="h-4 w-4" />
                      <span>Connect YouTube Channel</span>
                    </button>
                  </div>
                ) : (
                  <div className="space-y-2.5">
                    <div className="flex items-center gap-2 rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-3 py-1.5 text-[11px] text-emerald-200">
                      <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-400" />
                      <span className="truncate font-semibold">
                        Connected: {ytStatus.channel_title || "YouTube Channel"}
                      </span>
                    </div>

                    <input
                      type="text"
                      value={ytTitle}
                      onChange={(e) => setYtTitle(e.target.value)}
                      placeholder="YouTube video title"
                      className="w-full rounded-xl border border-white/10 bg-obsidian-900 px-3 py-2 text-xs text-white focus:border-gold-400 focus:outline-none"
                    />

                    <textarea
                      rows={2}
                      value={ytDescription}
                      onChange={(e) => setYtDescription(e.target.value)}
                      placeholder="Video description"
                      className="w-full rounded-xl border border-white/10 bg-obsidian-900 px-3 py-1.5 text-xs text-slate-200 focus:border-gold-400 focus:outline-none"
                    />

                    <div className="grid grid-cols-2 gap-2 text-[11px]">
                      <select
                        value={ytPrivacy}
                        onChange={(e) =>
                          setYtPrivacy(e.target.value as "private" | "unlisted" | "public")
                        }
                        className="rounded-xl border border-white/10 bg-obsidian-900 px-2.5 py-2 text-xs text-white focus:border-gold-400 focus:outline-none"
                      >
                        <option value="unlisted">Privacy: Unlisted</option>
                        <option value="private">Privacy: Private</option>
                        <option value="public">Privacy: Public</option>
                      </select>

                      <select
                        value={ytIncludeDub && job.dub_audio_url ? "dub" : "orig"}
                        onChange={(e) => setYtIncludeDub(e.target.value === "dub")}
                        disabled={!job.dub_audio_url}
                        className="rounded-xl border border-white/10 bg-obsidian-900 px-2.5 py-2 text-xs text-white focus:border-gold-400 focus:outline-none disabled:opacity-60"
                      >
                        <option value="dub">Audio: With Auto-Dub</option>
                        <option value="orig">Audio: Original Only</option>
                      </select>
                    </div>

                    <div className="flex flex-wrap gap-3 text-[11px] text-slate-300">
                      <label className="inline-flex items-center gap-1.5 cursor-pointer">
                        <input
                          type="checkbox"
                          checked={ytUploadRw}
                          onChange={(e) => setYtUploadRw(e.target.checked)}
                          className="accent-amber-400"
                        />
                        <span>Attach RW/Orig .SRT</span>
                      </label>
                      <label className="inline-flex items-center gap-1.5 cursor-pointer">
                        <input
                          type="checkbox"
                          checked={ytUploadEn}
                          onChange={(e) => setYtUploadEn(e.target.checked)}
                          className="accent-amber-400"
                        />
                        <span>Attach English .SRT</span>
                      </label>
                    </div>

                    <button
                      type="button"
                      disabled={ytUploading}
                      onClick={() => void handleUploadYouTube()}
                      className="flex w-full items-center justify-center gap-2 rounded-xl bg-red-600 px-4 py-2.5 text-xs font-extrabold text-white hover:bg-red-500 transition disabled:opacity-60"
                    >
                      {ytUploading ? (
                        <Loader2 className="h-4 w-4 animate-spin" />
                      ) : (
                        <Upload className="h-4 w-4" />
                      )}
                      <span>
                        {ytUploading
                          ? `Uploading to YouTube (${ytProgress?.percent ?? 0}%)...`
                          : "Upload Video & Subtitles to YouTube"}
                      </span>
                    </button>

                    {ytUploading && ytProgress && (
                      <div className="rounded-xl border border-gold-500/30 bg-obsidian-900/90 p-3 space-y-2">
                        <div className="flex items-center justify-between gap-2 text-[11px]">
                          <span className="truncate font-semibold text-gold-200">
                            {ytProgress.message}
                          </span>
                          <span className="shrink-0 font-mono font-bold text-gold-300">
                            {ytProgress.percent}%
                          </span>
                        </div>
                        <div className="h-2 w-full overflow-hidden rounded-full bg-white/10">
                          <div
                            className="h-full rounded-full bg-gradient-to-r from-red-500 via-amber-400 to-gold-400 transition-all duration-300"
                            style={{ width: `${Math.max(4, Math.min(100, ytProgress.percent))}%` }}
                          />
                        </div>
                      </div>
                    )}

                    {ytError && (
                      <div className="rounded-xl border border-red-500/40 bg-red-500/15 p-2.5 text-[11px] text-red-100 flex items-start gap-2">
                        <AlertTriangle className="h-4 w-4 shrink-0 text-red-400 mt-0.5" />
                        <div className="min-w-0 break-words">
                          <div className="font-bold text-red-200">YouTube Upload Failed</div>
                          <div className="mt-0.5 text-red-100/90">{ytError}</div>
                        </div>
                      </div>
                    )}

                    {(ytResult || job.youtube_url) && (
                      <div className="rounded-xl border border-emerald-400/35 bg-emerald-500/10 p-2.5 text-[11px] text-emerald-100 space-y-1.5">
                        <div className="font-bold text-emerald-300">
                          Published to YouTube!
                          {ytResult?.captions_uploaded && ytResult.captions_uploaded.length > 0 && (
                            <span className="ml-1.5 font-normal text-emerald-200">
                              (Subtitles: {ytResult.captions_uploaded.map((c) => c.toUpperCase()).join(", ")})
                            </span>
                          )}
                        </div>
                        <div className="flex flex-wrap gap-3">
                          <a
                            href={ytResult?.watch_url || job.youtube_url || "#"}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex items-center gap-1 underline hover:text-white"
                          >
                            <span>Watch on YouTube</span>
                            <ExternalLink className="h-3 w-3" />
                          </a>
                          {(ytResult?.studio_url || job.youtube_video_id) && (
                            <a
                              href={
                                ytResult?.studio_url ||
                                `https://studio.youtube.com/video/${job.youtube_video_id}/edit`
                              }
                              target="_blank"
                              rel="noreferrer"
                              className="inline-flex items-center gap-1 underline hover:text-white"
                            >
                              <span>Open YouTube Studio</span>
                              <ExternalLink className="h-3 w-3" />
                            </a>
                          )}
                        </div>
                        {ytResult?.privacy_status &&
                          ytResult?.requested_privacy_status &&
                          ytResult.privacy_status !== ytResult.requested_privacy_status && (
                            <div className="rounded-lg border border-amber-400/30 bg-amber-500/10 px-2 py-1 text-[10px] text-amber-200">
                              Note: YouTube set visibility to <strong>{ytResult.privacy_status}</strong> (requested {ytResult.requested_privacy_status}). You can change visibility in YouTube Studio.
                            </div>
                          )}
                        {ytResult?.caption_warnings && ytResult.caption_warnings.length > 0 && (
                          <div className="rounded-lg border border-amber-400/30 bg-amber-500/10 px-2 py-1 text-[10px] text-amber-200">
                            Subtitle note: {ytResult.caption_warnings.join(" | ")}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                )}
              </div>
            ) : (
              <div className="rounded-2xl border border-red-500/20 bg-obsidian-950/60 px-4 py-3 text-[11px] text-slate-300 flex items-start gap-2.5">
                <Youtube className="h-4 w-4 shrink-0 text-red-400 mt-0.5" />
                <span>
                  <strong className="text-white">Direct YouTube Publishing:</strong> Sign in to connect your channel and upload processed videos (with or without Ijambo Auto-Dub) plus .SRT subtitle tracks in one click.
                </span>
              </div>
            )}

            {/* Collapsible YouTube Studio Upload Tip */}
            <div className="rounded-2xl border border-white/10 bg-obsidian-950/70">
              <button
                type="button"
                onClick={() => setYtTipOpen((o) => !o)}
                className="flex w-full items-center justify-between px-4 py-3 text-left text-xs font-semibold text-gold-300"
              >
                <span className="inline-flex items-center gap-2">
                  <Info className="h-4 w-4" />
                  {t("editor_yt_tip_title")}
                </span>
                {ytTipOpen ? (
                  <ChevronUp className="h-4 w-4" />
                ) : (
                  <ChevronDown className="h-4 w-4" />
                )}
              </button>
              {ytTipOpen && (
                <div className="border-t border-white/10 px-4 py-3 text-xs leading-relaxed text-slate-300">
                  {t("editor_yt_tip_body")}
                </div>
              )}
            </div>

            {/* Member-only Save & Regenerate Dub Controls */}
            {!readOnlyDemo && (
              <div className="space-y-3 border-t border-white/10 pt-4">
                <button
                  type="button"
                  disabled={saving}
                  onClick={() => void handleSave()}
                  className="flex w-full items-center justify-center gap-2 rounded-xl border border-emerald-400/40 bg-emerald-500/15 py-2.5 text-xs font-bold text-emerald-200 hover:bg-emerald-500/25 transition disabled:opacity-50"
                >
                  {saving ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <Save className="h-4 w-4" />
                  )}
                  <span>{t("editor_save")}</span>
                </button>

                <div className="flex gap-2">
                  <select
                    value={selectedVoice}
                    onChange={(e) => setSelectedVoice(e.target.value)}
                    className="flex-1 rounded-xl border border-white/15 bg-obsidian-950 px-3 py-2 text-xs text-white focus:border-gold-400 focus:outline-none"
                  >
                    {voiceList.map((v) => (
                      <option key={v.id} value={v.id}>
                        {v.label}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    disabled={redubbing}
                    onClick={() => void handleRegenerateDub()}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-gold-400/40 bg-gold-500/15 px-3.5 py-2 text-xs font-bold text-gold-200 hover:bg-gold-500/25 transition disabled:opacity-50"
                  >
                    {redubbing ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Mic className="h-3.5 w-3.5" />
                    )}
                    <span>{t("editor_redub")}</span>
                  </button>
                </div>
              </div>
            )}

            {toast && (
              <div className="rounded-xl border border-gold-500/30 bg-gold-500/10 px-3.5 py-2 text-xs font-medium text-gold-200">
                {toast}
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Synchronized Dual-Track Subtitle Cue Table */}
      <div className="overflow-hidden rounded-3xl border border-white/10 bg-obsidian-900/90 shadow-xl">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/10 px-5 py-3.5">
          <div className="flex items-center gap-2">
            <Sparkles className="h-4 w-4 text-gold-400" />
            <h3 className="font-display text-base font-bold text-white">
              Synchronized Multilingual Cue Editor ({cues.length} verified cues)
            </h3>
          </div>
          <span className="text-xs text-slate-400">
            Click any cue timestamp to jump the player · Max 42 chars/line
          </span>
        </div>

        <div className="max-h-[460px] overflow-y-auto divide-y divide-white/5">
          {cues.map((cue, idx) => {
            const isActive = activeCue?.id === cue.id;
            const rwMax = getLineOverflow(cue.rw);
            const enMax = getLineOverflow(cue.en);
            const warn = rwMax > 42 || enMax > 42;

            return (
              <div
                key={cue.id}
                className={`grid gap-3 px-4 py-3.5 transition sm:grid-cols-12 items-start ${
                  isActive
                    ? "bg-gold-500/10 border-l-4 border-l-gold-400"
                    : "hover:bg-white/[0.03]"
                }`}
              >
                {/* Index & Clickable Timestamp */}
                <div className="sm:col-span-2 flex sm:flex-col gap-2 items-center sm:items-start">
                  <button
                    type="button"
                    onClick={() => seekTo(cue.start)}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-gold-500/30 bg-obsidian-950 px-2.5 py-1 font-mono text-xs font-bold text-gold-300 hover:bg-gold-500 hover:text-obsidian-950 transition"
                  >
                    <span>#{cue.index}</span>
                    <span>{formatTimeShort(cue.start)}</span>
                  </button>
                  {!readOnlyDemo ? (
                    <div className="flex items-center gap-1 text-[11px] font-mono text-slate-400">
                      <input
                        type="number"
                        step="0.1"
                        value={cue.start}
                        onChange={(e) =>
                          updateCueField(cue.id, "start", Number(e.target.value))
                        }
                        className="w-16 rounded border border-white/10 bg-obsidian-950 px-1.5 py-0.5 text-slate-200"
                      />
                      <span>→</span>
                      <input
                        type="number"
                        step="0.1"
                        value={cue.end}
                        onChange={(e) =>
                          updateCueField(cue.id, "end", Number(e.target.value))
                        }
                        className="w-16 rounded border border-white/10 bg-obsidian-950 px-1.5 py-0.5 text-slate-200"
                      />
                    </div>
                  ) : (
                    <span className="font-mono text-[11px] text-slate-500">
                      → {formatTimeShort(cue.end)}
                    </span>
                  )}
                </div>

                {/* Kinyarwanda / Original Speech Track */}
                <div className="sm:col-span-4">
                  <div className="mb-1 flex items-center justify-between text-[11px]">
                    <div className="flex items-center gap-1.5">
                      <span className="font-semibold text-gold-300/90">
                        {getLangBadge(cue.detected_language).short === "FR"
                          ? "French (fr)"
                          : getLangBadge(cue.detected_language).short === "EN"
                          ? "English (en)"
                          : "Kinyarwanda (rw)"}
                      </span>
                      <span
                        className={`rounded-full border px-1.5 py-0.2 text-[9px] font-bold ${
                          getLangBadge(cue.detected_language).cls
                        }`}
                      >
                        {getLangBadge(cue.detected_language).dubbed
                          ? "Auto-Dubbed"
                          : "Original Voice"}
                      </span>
                    </div>
                    <span
                      className={
                        rwMax > 42 ? "font-bold text-amber-400" : "text-slate-500"
                      }
                    >
                      {rwMax}/42
                    </span>
                  </div>
                  {readOnlyDemo ? (
                    <p
                      onClick={() => seekTo(cue.start)}
                      className="cursor-pointer text-sm text-slate-100 whitespace-pre-line"
                    >
                      {cue.rw}
                    </p>
                  ) : (
                    <textarea
                      rows={2}
                      value={cue.rw}
                      onChange={(e) => updateCueField(cue.id, "rw", e.target.value)}
                      className="w-full rounded-xl border border-white/10 bg-obsidian-950 px-3 py-2 text-sm text-white focus:border-gold-400 focus:outline-none"
                    />
                  )}
                </div>

                {/* English Translation Track */}
                <div className="sm:col-span-4">
                  <div className="mb-1 flex items-center justify-between text-[11px]">
                    <span className="font-semibold text-sky-300/90">English (en)</span>
                    <span
                      className={
                        enMax > 42 ? "font-bold text-amber-400" : "text-slate-500"
                      }
                    >
                      {enMax}/42
                    </span>
                  </div>
                  {readOnlyDemo ? (
                    <p
                      onClick={() => seekTo(cue.start)}
                      className="cursor-pointer text-sm text-slate-200 whitespace-pre-line"
                    >
                      {cue.en}
                    </p>
                  ) : (
                    <textarea
                      rows={2}
                      value={cue.en}
                      onChange={(e) => updateCueField(cue.id, "en", e.target.value)}
                      className="w-full rounded-xl border border-white/10 bg-obsidian-950 px-3 py-2 text-sm text-white focus:border-sky-400 focus:outline-none"
                    />
                  )}
                </div>

                {/* Actions & Warnings */}
                <div className="sm:col-span-2 flex sm:flex-col items-end justify-end gap-1.5">
                  {warn && (
                    <span
                      title="A line exceeds YouTube's 42-character recommendation"
                      className="inline-flex items-center gap-1 rounded-full bg-amber-500/15 px-2 py-0.5 text-[10px] font-bold text-amber-300"
                    >
                      <AlertTriangle className="h-3 w-3" />
                      &gt;42 chars
                    </span>
                  )}

                  {!readOnlyDemo && (
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        disabled={retranslatingId === cue.id}
                        onClick={() => void handleRetranslate(cue, idx)}
                        title="Re-translate Kinyarwanda text to English"
                        className="inline-flex items-center gap-1 rounded-lg border border-sky-400/30 bg-sky-500/10 px-2.5 py-1.5 text-[11px] font-bold text-sky-200 hover:bg-sky-500/20 transition"
                      >
                        {retranslatingId === cue.id ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <RefreshCw className="h-3.5 w-3.5" />
                        )}
                        <span>Re-translate</span>
                      </button>

                      <button
                        type="button"
                        onClick={() => deleteCue(cue.id)}
                        title="Delete cue"
                        className="rounded-lg border border-red-500/30 bg-red-500/10 p-1.5 text-red-300 hover:bg-red-500/25 transition"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
