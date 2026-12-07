"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  ChevronDown,
  ChevronUp,
  Download,
  Headphones,
  Info,
  Loader2,
  Mic,
  RefreshCw,
  Save,
  Sparkles,
  Trash2,
  Volume2,
  VolumeX,
} from "lucide-react";
import {
  downloadSrtTrack,
  regenerateDubApi,
  retranslateCueApi,
  saveJobCues,
} from "@/lib/api";
import type { GeminiVoice, SermonJob, SubtitleCue } from "@/lib/types";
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

export function ReviewEditor({
  job,
  voices = [],
  readOnlyDemo = false,
  onJobUpdated,
}: ReviewEditorProps) {
  const { t } = useLanguage();
  const { idToken } = useAuth();

  const videoRef = useRef<HTMLVideoElement | null>(null);
  const dubAudioRef = useRef<HTMLAudioElement | null>(null);

  const [cues, setCues] = useState<SubtitleCue[]>(job.cues || []);
  const [subMode, setSubMode] = useState<SubtitleMode>("both");
  const [dubEnabled, setDubEnabled] = useState<boolean>(Boolean(job.dub_audio_url));
  const [originalDuckVolume, setOriginalDuckVolume] = useState<number>(0.12);
  const [currentTime, setCurrentTime] = useState<number>(0);

  const [saving, setSaving] = useState(false);
  const [redubbing, setRedubbing] = useState(false);
  const [selectedVoice, setSelectedVoice] = useState(job.dub_voice || "Charon");
  const [retranslatingId, setRetranslatingId] = useState<string | null>(null);
  const [ytTipOpen, setYtTipOpen] = useState(false);
  const [toast, setToast] = useState<string>("");

  useEffect(() => {
    setCues(job.cues || []);
    setSelectedVoice(job.dub_voice || "Charon");
    setDubEnabled(Boolean(job.dub_audio_url));
  }, [job.id, job.cues, job.dub_audio_url, job.dub_voice]);

  // Synchronize Gemini AI Dubbing Audio Track with the HTML5 Video Player
  useEffect(() => {
    const vid = videoRef.current;
    const dub = dubAudioRef.current;
    if (!vid) return;

    const applyVolumes = () => {
      if (dubEnabled && job.dub_audio_url && dub) {
        vid.volume = originalDuckVolume;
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
      setCurrentTime(vid.currentTime);
      if (dub && job.dub_audio_url) {
        if (Math.abs(dub.currentTime - vid.currentTime) > 0.18) {
          dub.currentTime = vid.currentTime;
        }
        if (dubEnabled && !vid.paused && dub.paused) {
          void dub.play().catch(() => {});
        }
      }
    };

    const handlePlay = () => {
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
  }, [dubEnabled, originalDuckVolume, job.dub_audio_url]);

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
      setToast("Saved updated subtitles & YouTube .SRT tracks to Firebase.");
    } catch (err) {
      setToast(err instanceof Error ? err.message : "Failed saving edits.");
    } finally {
      setSaving(false);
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
      setToast(`Gemini AI voiceover regenerated with ${selectedVoice} and saved to Firebase.`);
    } catch (err) {
      setToast(err instanceof Error ? err.message : "Failed regenerating Gemini dub.");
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

  return (
    <div className="space-y-6">
      {/* Top Player + Controls */}
      <div className="grid gap-6 lg:grid-cols-12">
        {/* Video Player with Live Subtitle Overlay & Gemini Auto-Dubbing */}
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

            {/* Hidden synchronized Gemini AI Auto-Dubbing audio track */}
            {job.dub_audio_url && (
              <audio
                ref={dubAudioRef}
                src={job.dub_audio_url}
                preload="auto"
                crossOrigin="anonymous"
              />
            )}

            {/* Live Subtitle Preview Overlay */}
            {subMode !== "off" && activeCue && (
              <div className="pointer-events-none absolute bottom-14 left-4 right-4 flex flex-col items-center gap-1.5 text-center">
                {(subMode === "rw" || subMode === "both") && activeCue.rw && (
                  <div className="max-w-2xl rounded-xl bg-black/80 px-4 py-1.5 text-sm sm:text-base font-semibold text-gold-300 shadow-lg backdrop-blur-sm whitespace-pre-line">
                    {activeCue.rw}
                  </div>
                )}
                {(subMode === "en" || subMode === "both") && activeCue.en && (
                  <div className="max-w-2xl rounded-xl bg-obsidian-950/90 border border-white/15 px-4 py-1.5 text-sm sm:text-base font-bold text-white shadow-lg backdrop-blur-sm whitespace-pre-line">
                    {activeCue.en}
                  </div>
                )}
              </div>
            )}
          </div>

          {/* Player Bar: Gemini Auto-Dubbing Toggle + Subtitle Track Switcher */}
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

            {/* Speech & Music Filter Stats Strip */}
            <div className="grid grid-cols-2 gap-2.5 border-t border-white/10 pt-3 sm:grid-cols-4 text-xs">
              <div className="rounded-xl bg-obsidian-950/70 p-2.5">
                <div className="text-slate-400">Verified RW Cues</div>
                <div className="mt-0.5 font-bold text-emerald-300">{cues.length}</div>
              </div>
              <div className="rounded-xl bg-obsidian-950/70 p-2.5">
                <div className="text-slate-400">Music / Silence Trimmed</div>
                <div className="mt-0.5 font-bold text-gold-300">
                  {Math.round(job.stats?.music_or_silence_trimmed_seconds || 0)}s
                </div>
              </div>
              <div className="rounded-xl bg-obsidian-950/70 p-2.5">
                <div className="text-slate-400">Non-RW Dropped</div>
                <div className="mt-0.5 font-bold text-sky-300">
                  {job.stats?.non_kinyarwanda_segments_dropped || 0}
                </div>
              </div>
              <div className="rounded-xl bg-obsidian-950/70 p-2.5">
                <div className="text-slate-400">Gemini Voice</div>
                <div className="mt-0.5 font-bold text-white">
                  {job.dub_audio_url ? job.dub_voice || "Charon" : "Off"}
                </div>
              </div>
            </div>
          </div>
        </div>

        {/* Right Panel: Export Bar + Voice Regeneration + YouTube Guide */}
        <div className="lg:col-span-5 space-y-4">
          <div className="rounded-3xl border border-white/10 bg-obsidian-900/90 p-5 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="font-display text-lg font-bold text-white">
                Export & YouTube Studio Kit
              </h3>
              <span className="rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-[11px] font-bold text-emerald-300">
                UTF-8 · Zero Overlap
              </span>
            </div>

            <div className="grid gap-2.5">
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
                className="flex items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-gold-400 to-gold-600 px-4 py-3 text-sm font-extrabold text-obsidian-950 shadow-lg shadow-gold-500/20 hover:brightness-110 transition"
              >
                <Download className="h-4 w-4" />
                <span>{t("editor_dl_rw")}</span>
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
                className="flex items-center justify-center gap-2 rounded-xl border border-gold-400/50 bg-obsidian-800 px-4 py-3 text-sm font-bold text-white hover:bg-gold-500/15 transition"
              >
                <Download className="h-4 w-4 text-gold-400" />
                <span>{t("editor_dl_en")}</span>
              </button>

              {job.dub_audio_url && (
                <a
                  href={job.dub_audio_url}
                  download={`${stem}_dub_en.mp3`}
                  target="_blank"
                  rel="noreferrer"
                  className="flex items-center justify-center gap-2 rounded-xl border border-white/15 bg-obsidian-950 px-4 py-2.5 text-xs font-bold text-slate-200 hover:border-gold-400/40 hover:text-white transition"
                >
                  <Headphones className="h-4 w-4 text-gold-400" />
                  <span>{t("editor_dl_dub")}</span>
                </a>
              )}
            </div>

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
              Synchronized Dual-Track Cue Editor ({cues.length} Kinyarwanda-verified cues)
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

                {/* Kinyarwanda Track */}
                <div className="sm:col-span-4">
                  <div className="mb-1 flex items-center justify-between text-[11px]">
                    <span className="font-semibold text-gold-300/90">Kinyarwanda (rw)</span>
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
