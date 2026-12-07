"use client";

import React, { useEffect, useState } from "react";
import { CheckCircle2, CloudUpload, Cpu, Languages, Loader2, Mic, Save, XCircle } from "lucide-react";
import { API_BASE, fetchJob } from "@/lib/api";
import type { JobStage, SermonJob } from "@/lib/types";
import { useAuth } from "./AuthContext";

interface ProcessingProgressProps {
  job: SermonJob;
  onJobUpdated: (job: SermonJob) => void;
}

const STAGES: { key: JobStage; label: string; icon: React.ReactNode }[] = [
  { key: "audio_prep", label: "Audio Prep & Music VAD", icon: <Cpu className="h-4 w-4" /> },
  { key: "uploading_gcs", label: "Uploading Mono to GCS", icon: <CloudUpload className="h-4 w-4" /> },
  { key: "transcribing", label: "Transcribing RW/FR/EN", icon: <Mic className="h-4 w-4" /> },
  { key: "cleaning_translating", label: "Cleaning & Translating", icon: <Languages className="h-4 w-4" /> },
  { key: "generating_dub", label: "Ijambo Auto-Dub (RW)", icon: <Mic className="h-4 w-4" /> },
  { key: "saving_firebase", label: "Preparing 24h Export", icon: <Save className="h-4 w-4" /> },
  { key: "ready", label: "Ready", icon: <CheckCircle2 className="h-4 w-4" /> },
];

const ORDER: Record<JobStage, number> = {
  queued: 0,
  audio_prep: 1,
  uploading_gcs: 2,
  transcribing: 3,
  cleaning_translating: 4,
  generating_dub: 5,
  saving_firebase: 6,
  ready: 7,
  failed: 99,
};

export function ProcessingProgress({ job, onJobUpdated }: ProcessingProgressProps) {
  const { idToken } = useAuth();
  const [liveStage, setLiveStage] = useState<JobStage>(job.stage);
  const [liveProgress, setLiveProgress] = useState<number>(job.progress);
  const [liveMessage, setLiveMessage] = useState<string>(job.status_message);
  const [liveError, setLiveError] = useState<string | null>(job.error || null);

  useEffect(() => {
    setLiveStage(job.stage);
    setLiveProgress(job.progress);
    setLiveMessage(job.status_message);
    setLiveError(job.error || null);
  }, [job.id, job.stage, job.progress, job.status_message, job.error]);

  useEffect(() => {
    if (!idToken || job.stage === "ready" || job.stage === "failed") return;

    let closed = false;
    const sseUrl = `${API_BASE}/api/jobs/${job.id}/events?token=${encodeURIComponent(idToken)}`;
    const es = new EventSource(sseUrl);

    es.onmessage = (evt) => {
      try {
        const data = JSON.parse(evt.data);
        if (data.stage) setLiveStage(data.stage);
        if (typeof data.progress === "number") setLiveProgress(data.progress);
        if (data.status_message) setLiveMessage(data.status_message);
        if (data.error) setLiveError(data.error);
        if (data.stage === "ready" || data.stage === "failed") {
          es.close();
          if (!closed) {
            void fetchJob(idToken, job.id).then((res) => onJobUpdated(res.job));
          }
        }
      } catch {
        // ignore keepalive
      }
    };

    // Fallback polling every 5s in case SSE reconnects across Cloud Run proxy
    const interval = window.setInterval(async () => {
      if (closed) return;
      try {
        const res = await fetchJob(idToken, job.id);
        setLiveStage(res.job.stage);
        setLiveProgress(res.job.progress);
        setLiveMessage(res.job.status_message);
        setLiveError(res.job.error || null);
        if (res.job.stage === "ready" || res.job.stage === "failed") {
          onJobUpdated(res.job);
          window.clearInterval(interval);
          es.close();
        }
      } catch {
        // retry next tick
      }
    }, 5000);

    return () => {
      closed = true;
      es.close();
      window.clearInterval(interval);
    };
  }, [idToken, job.id, job.stage, onJobUpdated]);

  const currentIdx = ORDER[liveStage] ?? 0;

  return (
    <div className="rounded-3xl border border-gold-500/25 bg-obsidian-900/90 p-6 sm:p-8 shadow-xl">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="inline-flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-gold-400">
            {liveStage === "failed" ? (
              <XCircle className="h-4 w-4 text-red-400" />
            ) : liveStage === "ready" ? (
              <CheckCircle2 className="h-4 w-4 text-emerald-400" />
            ) : (
              <Loader2 className="h-4 w-4 animate-spin" />
            )}
            <span>{job.title}</span>
          </div>
          <h3 className="mt-1 font-display text-xl font-bold text-white">
            {liveMessage}
          </h3>
        </div>
        <div className="rounded-2xl border border-white/10 bg-obsidian-950 px-4 py-2 font-mono text-lg font-bold text-gold-300">
          {liveProgress}%
        </div>
      </div>

      {/* Progress Bar */}
      <div className="mt-5 h-3 w-full overflow-hidden rounded-full bg-obsidian-950">
        <div
          className={`h-full rounded-full transition-all duration-500 ${
            liveStage === "failed"
              ? "bg-red-500"
              : "bg-gradient-to-r from-gold-500 via-gold-300 to-emerald-400"
          }`}
          style={{ width: `${Math.max(4, liveProgress)}%` }}
        />
      </div>

      {/* Stepper */}
      <div className="mt-6 grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-7">
        {STAGES.map((step) => {
          const stepIdx = ORDER[step.key];
          const done = liveStage !== "failed" && currentIdx > stepIdx;
          const active = liveStage === step.key;
          return (
            <div
              key={step.key}
              className={`rounded-2xl border p-3 text-xs transition ${
                active
                  ? "border-gold-400 bg-gold-500/15 text-gold-200"
                  : done
                  ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-300"
                  : "border-white/10 bg-obsidian-950/60 text-slate-500"
              }`}
            >
              <div className="mb-1.5 flex items-center justify-between">
                {step.icon}
                {done && <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />}
                {active && liveStage !== "ready" && (
                  <Loader2 className="h-3.5 w-3.5 animate-spin text-gold-300" />
                )}
              </div>
              <div className="font-semibold leading-snug">{step.label}</div>
            </div>
          );
        })}
      </div>

      {liveError && (
        <div className="mt-5 rounded-2xl border border-red-500/40 bg-red-500/10 p-4 text-sm text-red-200">
          <strong>Error:</strong> {liveError}
          <div className="mt-1 text-xs text-red-300/80">
            Any credits charged for this run were automatically refunded to your account.
          </div>
        </div>
      )}
    </div>
  );
}
