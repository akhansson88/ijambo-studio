"use client";

import React, { useEffect, useRef, useState } from "react";
import {
  Clock,
  Coins,
  FileVideo,
  HardDrive,
  Info,
  Mic,
  ShieldCheck,
  Sparkles,
  UploadCloud,
} from "lucide-react";
import {
  createGoogleDriveJob,
  estimateProcessingCost,
  uploadSermonVideo,
} from "@/lib/api";
import type { CostEstimate, GeminiVoice, ProcessingMode, SermonJob } from "@/lib/types";
import { useAuth } from "./AuthContext";
import { useLanguage } from "./LanguageContext";

interface UploadEstimatorProps {
  voices: GeminiVoice[];
  onJobCreated: (job: SermonJob) => void;
  onUpgradeNeeded: () => void;
}

export function UploadEstimator({
  voices,
  onJobCreated,
  onUpgradeNeeded,
}: UploadEstimatorProps) {
  const { t } = useLanguage();
  const { idToken, profile, refreshAccount } = useAuth();
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const [sourceTab, setSourceTab] = useState<"file" | "drive">("file");
  const [file, setFile] = useState<File | null>(null);
  const [driveUrl, setDriveUrl] = useState("");
  const [title, setTitle] = useState("");
  const [durationSec, setDurationSec] = useState<number>(0);
  const [estimate, setEstimate] = useState<CostEstimate | null>(null);
  const [mode, setMode] = useState<ProcessingMode>("standard");
  const [enableDubbing, setEnableDubbing] = useState(true);
  const [dubVoice, setDubVoice] = useState("Charon");
  const [glossary, setGlossary] = useState(
    "Yesu Kristo, Bibiliya, Zaburi, Umwuka Wera, Refresh Europe"
  );
  const [dragActive, setDragActive] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  const handleFilePicked = (picked: File) => {
    setFile(picked);
    setError("");
    if (!title) {
      setTitle(picked.name.replace(/\.[^.]+$/, ""));
    }
    // Probe duration instantly on the client via HTML5 video metadata
    const url = URL.createObjectURL(picked);
    const vid = document.createElement("video");
    vid.preload = "metadata";
    vid.onloadedmetadata = () => {
      const dur = vid.duration;
      URL.revokeObjectURL(url);
      if (Number.isFinite(dur) && dur > 0) {
        setDurationSec(dur);
      }
    };
    vid.src = url;
  };

  useEffect(() => {
    if (durationSec <= 0) {
      setEstimate(null);
      return;
    }
    void estimateProcessingCost(durationSec, enableDubbing)
      .then(setEstimate)
      .catch(() => {
        // Local math fallback if API unreachable
        const mins = Math.max(1, Math.ceil(durationSec / 60));
        const dub = enableDubbing ? mins : 0;
        setEstimate({
          duration_seconds: durationSec,
          duration_minutes: Number((durationSec / 60).toFixed(2)),
          standard_stt_cost_usd: Number(((durationSec / 60) * 0.016).toFixed(4)),
          dynamic_batch_stt_cost_usd: Number(((durationSec / 60) * 0.003).toFixed(4)),
          credits_standard: mins + dub,
          credits_dynamic_batch: Math.max(1, Math.ceil(mins * 0.5)) + dub,
          credits_dubbing_addon: dub,
        });
      });
  }, [durationSec, enableDubbing]);

  const selectedCredits = estimate
    ? mode === "standard"
      ? estimate.credits_standard
      : estimate.credits_dynamic_batch
    : 0;

  const notEnoughCredits =
    profile && selectedCredits > 0 && profile.credits_balance < selectedCredits;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!idToken) return;
    setError("");
    setSubmitting(true);
    try {
      if (sourceTab === "file") {
        if (!file) {
          setError("Please select a sermon video file first.");
          setSubmitting(false);
          return;
        }
        const res = await uploadSermonVideo(idToken, {
          file,
          title: title || file.name,
          processingMode: mode,
          enableDubbing,
          dubVoice,
          glossary,
        });
        await refreshAccount();
        onJobCreated(res.job);
      } else {
        const trimmed = driveUrl.trim();
        if (!trimmed) {
          setError("Please paste a Google Drive video share link.");
          setSubmitting(false);
          return;
        }
        if (/youtube\.com|youtu\.be/i.test(trimmed)) {
          setError(
            "YouTube links cannot be imported directly under YouTube policy. Download your own video from YouTube Studio (Content → ⋮ → Download) and use Upload Video File, or paste a Google Drive link."
          );
          setSubmitting(false);
          return;
        }
        const res = await createGoogleDriveJob(idToken, {
          driveUrl: trimmed,
          title: title.trim() || undefined,
          processingMode: mode,
          enableDubbing,
          dubVoice,
          glossary: glossary
            .split(",")
            .map((s) => s.trim())
            .filter(Boolean),
        });
        await refreshAccount();
        onJobCreated(res.job);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setSubmitting(false);
    }
  };

  const voiceOptions =
    voices.length > 0
      ? voices
      : [
          { id: "Charon", label: "Charon (Warm Pastoral Male)", gender: "male" },
          { id: "Fenrir", label: "Fenrir (Authoritative Preacher Male)", gender: "male" },
          { id: "Kore", label: "Kore (Clear Warm Female)", gender: "female" },
          { id: "Aoede", label: "Aoede (Expressive Narrator Female)", gender: "female" },
          { id: "Puck", label: "Puck (Dynamic Youthful Male)", gender: "male" },
        ];

  return (
    <form
      onSubmit={(e) => void handleSubmit(e)}
      className="rounded-3xl border border-white/10 bg-obsidian-900/85 p-6 sm:p-8 shadow-2xl space-y-6"
    >
      {/* Source Tabs */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="inline-flex rounded-xl border border-white/10 bg-obsidian-950 p-1">
          <button
            type="button"
            onClick={() => {
              setSourceTab("file");
              setError("");
            }}
            className={`inline-flex items-center gap-2 rounded-lg px-4 py-2 text-xs font-bold transition ${
              sourceTab === "file"
                ? "bg-gold-500 text-obsidian-950"
                : "text-slate-300 hover:text-white"
            }`}
          >
            <UploadCloud className="h-4 w-4" />
            <span>{t("upload_tab_file")}</span>
          </button>
          <button
            type="button"
            onClick={() => {
              setSourceTab("drive");
              setError("");
            }}
            className={`inline-flex items-center gap-2 rounded-lg px-4 py-2 text-xs font-bold transition ${
              sourceTab === "drive"
                ? "bg-gold-500 text-obsidian-950"
                : "text-slate-300 hover:text-white"
            }`}
          >
            <HardDrive className="h-4 w-4" />
            <span>{t("upload_tab_drive")}</span>
          </button>
        </div>

        <div className="inline-flex items-center gap-1.5 text-xs font-medium text-emerald-300">
          <ShieldCheck className="h-4 w-4" />
          <span>RW + FR + EN Subtitles · FR/EN Never Dubbed · 24h Auto-Delete</span>
        </div>
      </div>

      {/* Dropzone or Google Drive input */}
      {sourceTab === "file" ? (
        <div className="space-y-3">
          <div
            onDragOver={(e) => {
              e.preventDefault();
              setDragActive(true);
            }}
            onDragLeave={() => setDragActive(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDragActive(false);
              const dropped = e.dataTransfer.files?.[0];
              if (dropped) handleFilePicked(dropped);
            }}
            onClick={() => fileInputRef.current?.click()}
            className={`cursor-pointer rounded-2xl border-2 border-dashed p-8 text-center transition ${
              dragActive
                ? "border-gold-400 bg-gold-500/10"
                : file
                ? "border-emerald-400/50 bg-emerald-500/5"
                : "border-white/15 bg-obsidian-950/60 hover:border-gold-400/50"
            }`}
          >
            <input
              ref={fileInputRef}
              type="file"
              accept=".mp4,.mov,.mkv,.webm,video/*"
              className="hidden"
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) handleFilePicked(f);
              }}
            />
            <FileVideo className="mx-auto h-10 w-10 text-gold-400" />
            <div className="mt-3 text-base font-bold text-white">
              {file ? file.name : t("upload_drop")}
            </div>
            <p className="mt-1 text-xs text-slate-400">
              {file
                ? `${(file.size / (1024 * 1024)).toFixed(1)} MB · ${Math.floor(durationSec / 60)}m ${Math.round(durationSec % 60)}s detected`
                : t("upload_formats")}
            </p>
          </div>
          <div className="flex items-start gap-2 rounded-xl border border-white/10 bg-obsidian-950/50 px-3.5 py-2.5 text-xs text-slate-400">
            <Info className="mt-0.5 h-4 w-4 shrink-0 text-gold-400" />
            <span>{t("upload_yt_studio_tip")}</span>
          </div>
        </div>
      ) : (
        <div className="space-y-2.5">
          <label className="block text-xs font-bold uppercase tracking-wider text-slate-300">
            {t("upload_or_drive")}
          </label>
          <input
            type="url"
            value={driveUrl}
            onChange={(e) => setDriveUrl(e.target.value)}
            placeholder="https://drive.google.com/file/d/1aBcDeFgHiJkLmNoPqRsTuVwXyZ/view?usp=sharing"
            className="w-full rounded-xl border border-white/15 bg-obsidian-950 px-4 py-3 text-sm text-white placeholder:text-slate-500 focus:border-gold-400 focus:outline-none"
          />
          <div className="flex items-start gap-2 rounded-xl border border-emerald-500/20 bg-emerald-500/5 px-3.5 py-2.5 text-xs text-slate-300">
            <HardDrive className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" />
            <span>{t("upload_drive_hint")}</span>
          </div>
        </div>
      )}

      {/* Title + Cost Estimator Panel */}
      {estimate && (
        <div className="grid gap-3 rounded-2xl border border-gold-500/25 bg-obsidian-950/80 p-4 sm:grid-cols-3">
          <div>
            <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase text-slate-400">
              <Clock className="h-3.5 w-3.5 text-gold-400" />
              <span>Detected Duration</span>
            </div>
            <div className="mt-1 text-lg font-bold text-white">
              {estimate.duration_minutes} min
            </div>
          </div>
          <div>
            <div className="text-[11px] font-semibold uppercase text-slate-400">
              Est. Google Cloud STT V2 Cost
            </div>
            <div className="mt-1 text-sm font-semibold text-slate-200">
              Standard: <span className="text-gold-300">${estimate.standard_stt_cost_usd.toFixed(3)}</span> ·
              Economy: <span className="text-emerald-300">${estimate.dynamic_batch_stt_cost_usd.toFixed(3)}</span>
            </div>
          </div>
          <div>
            <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase text-slate-400">
              <Coins className="h-3.5 w-3.5 text-gold-400" />
              <span>Credits Required</span>
            </div>
            <div className="mt-1 text-lg font-bold text-gold-300">
              {selectedCredits} credits
              {enableDubbing && (
                <span className="ml-1.5 text-xs font-normal text-slate-400">
                  (incl. +{estimate.credits_dubbing_addon} Ijambo Auto-Dub)
                </span>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Mode Selector */}
      <div className="grid gap-3 sm:grid-cols-2">
        <button
          type="button"
          onClick={() => setMode("standard")}
          className={`rounded-2xl border p-4 text-left transition ${
            mode === "standard"
              ? "border-gold-400 bg-gold-500/10"
              : "border-white/10 bg-obsidian-950/50 hover:border-white/25"
          }`}
        >
          <div className="flex items-center justify-between">
            <span className="font-bold text-white">{t("upload_mode_std")}</span>
            <span className="rounded-full bg-gold-500/20 px-2 py-0.5 text-[11px] font-bold text-gold-300">
              Recommended
            </span>
          </div>
          <p className="mt-1 text-xs text-slate-400">{t("upload_mode_std_desc")}</p>
        </button>

        <button
          type="button"
          onClick={() => setMode("dynamic_batch")}
          className={`rounded-2xl border p-4 text-left transition ${
            mode === "dynamic_batch"
              ? "border-emerald-400 bg-emerald-500/10"
              : "border-white/10 bg-obsidian-950/50 hover:border-white/25"
          }`}
        >
          <div className="flex items-center justify-between">
            <span className="font-bold text-white">{t("upload_mode_dyn")}</span>
            <span className="rounded-full bg-emerald-500/20 px-2 py-0.5 text-[11px] font-bold text-emerald-300">
              Save 50% Credits
            </span>
          </div>
          <p className="mt-1 text-xs text-slate-400">{t("upload_mode_dyn_desc")}</p>
        </button>
      </div>

      {/* Ijambo Auto-Dub Option */}
      <div className="rounded-2xl border border-white/10 bg-obsidian-950/60 p-4 space-y-3">
        <label className="flex cursor-pointer items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <Mic className="h-4 w-4 text-gold-400" />
            <div>
              <span className="text-sm font-semibold text-white">
                {t("upload_dub_label")}
              </span>
              <div className="text-[11px] text-slate-400">
                Dubs Kinyarwanda speech only — French &amp; English stay in the speaker&apos;s original voice.
              </div>
            </div>
          </div>
          <input
            type="checkbox"
            checked={enableDubbing}
            onChange={(e) => setEnableDubbing(e.target.checked)}
            className="h-5 w-5 accent-amber-500"
          />
        </label>

        {enableDubbing && (
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-400">
              {t("upload_voice_label")}
            </label>
            <select
              value={dubVoice}
              onChange={(e) => setDubVoice(e.target.value)}
              className="w-full rounded-xl border border-white/15 bg-obsidian-900 px-3 py-2 text-sm text-white focus:border-gold-400 focus:outline-none"
            >
              {voiceOptions.map((v) => (
                <option key={v.id} value={v.id}>
                  {v.label}
                </option>
              ))}
            </select>
          </div>
        )}
      </div>

      {/* Sermon Title & Custom Glossary */}
      <div className="grid gap-4 sm:grid-cols-2">
        <div>
          <label className="mb-1 block text-xs font-semibold text-slate-300">
            Sermon Title
          </label>
          <input
            type="text"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="e.g. Generation without Revelation"
            className="w-full rounded-xl border border-white/15 bg-obsidian-950 px-3.5 py-2.5 text-sm text-white placeholder:text-slate-500 focus:border-gold-400 focus:outline-none"
          />
        </div>
        <div>
          <label className="mb-1 block text-xs font-semibold text-slate-300">
            {t("upload_glossary_label")}
          </label>
          <input
            type="text"
            value={glossary}
            onChange={(e) => setGlossary(e.target.value)}
            placeholder={t("upload_glossary_placeholder")}
            className="w-full rounded-xl border border-white/15 bg-obsidian-950 px-3.5 py-2.5 text-sm text-white placeholder:text-slate-500 focus:border-gold-400 focus:outline-none"
          />
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-red-500/40 bg-red-500/10 px-4 py-3 text-sm text-red-200">
          {error}
        </div>
      )}

      {notEnoughCredits ? (
        <button
          type="button"
          onClick={onUpgradeNeeded}
          className="flex w-full items-center justify-center gap-2 rounded-2xl bg-gradient-to-r from-amber-500 to-orange-600 py-3.5 text-sm font-bold text-white shadow-lg"
        >
          <Sparkles className="h-4 w-4" />
          <span>
            Needs {selectedCredits} credits (you have {profile?.credits_balance}) — Upgrade Plan
          </span>
        </button>
      ) : (
        <button
          type="submit"
          disabled={submitting}
          className="flex w-full items-center justify-center gap-2 rounded-2xl bg-gradient-to-r from-gold-400 to-gold-600 py-3.5 text-sm font-extrabold text-obsidian-950 shadow-lg shadow-gold-500/20 hover:brightness-110 transition disabled:opacity-50"
        >
          <Sparkles className="h-4 w-4" />
          <span>{submitting ? "Uploading & Starting..." : t("upload_submit")}</span>
        </button>
      )}
    </form>
  );
}
