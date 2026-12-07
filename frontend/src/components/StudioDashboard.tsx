"use client";

import React, { useState } from "react";
import {
  CheckCircle2,
  Clock,
  Coins,
  CreditCard,
  Crown,
  Film,
  Headphones,
  Loader2,
  Plus,
  Trash2,
} from "lucide-react";
import { createBillingPortalApi, deleteJobApi } from "@/lib/api";
import type { GeminiVoice, PlanTier, SermonJob } from "@/lib/types";
import { useAuth } from "./AuthContext";
import { useLanguage } from "./LanguageContext";
import { PricingSection } from "./PricingSection";
import { ProcessingProgress } from "./ProcessingProgress";
import { ReviewEditor } from "./ReviewEditor";
import { UploadEstimator } from "./UploadEstimator";

interface StudioDashboardProps {
  plans: PlanTier[];
  voices: GeminiVoice[];
}

export function StudioDashboard({ plans, voices }: StudioDashboardProps) {
  const { t } = useLanguage();
  const { profile, jobs, idToken, setJobs, refreshAccount } = useAuth();

  const [tab, setTab] = useState<"upload" | "library" | "billing">("library");
  const [selectedJobId, setSelectedJobId] = useState<string | null>(
    jobs[0]?.id || null
  );
  const [portalLoading, setPortalLoading] = useState(false);

  const selectedJob = jobs.find((j) => j.id === selectedJobId) || null;

  const handleJobCreated = (job: SermonJob) => {
    setJobs((prev) => [job, ...prev.filter((j) => j.id !== job.id)]);
    setSelectedJobId(job.id);
    setTab("library");
  };

  const handleJobUpdated = (updated: SermonJob) => {
    setJobs((prev) => prev.map((j) => (j.id === updated.id ? updated : j)));
    void refreshAccount();
  };

  const handleDeleteJob = async (jobId: string) => {
    if (!idToken) return;
    await deleteJobApi(idToken, jobId);
    setJobs((prev) => prev.filter((j) => j.id !== jobId));
    if (selectedJobId === jobId) setSelectedJobId(null);
  };

  const openPortal = async () => {
    if (!idToken) return;
    setPortalLoading(true);
    try {
      const { portal_url } = await createBillingPortalApi(idToken);
      window.location.href = portal_url;
    } catch {
      setTab("billing");
    } finally {
      setPortalLoading(false);
    }
  };

  return (
    <div className="mx-auto max-w-7xl px-4 py-10 sm:px-6 lg:px-8 space-y-8">
      {/* Member Account & Credits Header */}
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-3xl border border-gold-500/25 bg-gradient-to-r from-obsidian-900 via-obsidian-800 to-obsidian-900 p-6 shadow-xl">
        <div>
          <div className="inline-flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-gold-400">
            <Crown className="h-4 w-4" />
            <span>
              {profile?.plan ? `${profile.plan.toUpperCase()} PLAN` : "FREE TRIAL"}
            </span>
          </div>
          <h1 className="mt-1 font-display text-2xl sm:text-3xl font-extrabold text-white">
            {t("studio_title")} · {profile?.display_name || profile?.email}
          </h1>
          <p className="mt-0.5 text-xs text-slate-400">
            Videos stay ready for 24 hours — download MP4 &amp; .SRT files or upload directly to YouTube before automatic cleanup.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <div className="rounded-2xl border border-gold-500/35 bg-obsidian-950 px-5 py-3">
            <div className="text-[11px] font-semibold uppercase text-slate-400">
              Available Credits
            </div>
            <div className="mt-0.5 flex items-center gap-1.5 font-display text-2xl font-extrabold text-gold-300">
              <Coins className="h-5 w-5" />
              <span>{profile?.credits_balance ?? 0}</span>
            </div>
          </div>

          <button
            type="button"
            onClick={() => setTab("upload")}
            className="inline-flex items-center gap-2 rounded-2xl bg-gradient-to-r from-gold-400 to-gold-600 px-5 py-3.5 text-sm font-extrabold text-obsidian-950 shadow-lg shadow-gold-500/20 hover:brightness-110 transition"
          >
            <Plus className="h-4 w-4" />
            <span>{t("studio_new")}</span>
          </button>

          {profile?.stripe_customer_id ? (
            <button
              type="button"
              disabled={portalLoading}
              onClick={() => void openPortal()}
              className="inline-flex items-center gap-2 rounded-2xl border border-white/15 bg-obsidian-950 px-4 py-3.5 text-xs font-bold text-slate-200 hover:border-gold-400/50 transition"
            >
              <CreditCard className="h-4 w-4 text-gold-400" />
              <span>{portalLoading ? "Opening..." : t("studio_manage_billing")}</span>
            </button>
          ) : (
            <button
              type="button"
              onClick={() => setTab("billing")}
              className="inline-flex items-center gap-2 rounded-2xl border border-gold-400/40 bg-obsidian-950 px-4 py-3.5 text-xs font-bold text-gold-300 hover:bg-gold-500/10 transition"
            >
              <CreditCard className="h-4 w-4" />
              <span>{t("studio_upgrade")}</span>
            </button>
          )}
        </div>
      </div>

      {/* Studio Sub-Navigation */}
      <div className="flex flex-wrap gap-2 border-b border-white/10 pb-3">
        <button
          type="button"
          onClick={() => setTab("library")}
          className={`inline-flex items-center gap-2 rounded-xl px-4 py-2 text-sm font-bold transition ${
            tab === "library"
              ? "bg-gold-500 text-obsidian-950"
              : "text-slate-300 hover:bg-white/5 hover:text-white"
          }`}
        >
          <Film className="h-4 w-4" />
          <span>
            {t("studio_library")} ({jobs.length})
          </span>
        </button>

        <button
          type="button"
          onClick={() => setTab("upload")}
          className={`inline-flex items-center gap-2 rounded-xl px-4 py-2 text-sm font-bold transition ${
            tab === "upload"
              ? "bg-gold-500 text-obsidian-950"
              : "text-slate-300 hover:bg-white/5 hover:text-white"
          }`}
        >
          <Plus className="h-4 w-4" />
          <span>{t("studio_new")}</span>
        </button>

        <button
          type="button"
          onClick={() => setTab("billing")}
          className={`inline-flex items-center gap-2 rounded-xl px-4 py-2 text-sm font-bold transition ${
            tab === "billing"
              ? "bg-gold-500 text-obsidian-950"
              : "text-slate-300 hover:bg-white/5 hover:text-white"
          }`}
        >
          <CreditCard className="h-4 w-4" />
          <span>Plans & Credits</span>
        </button>
      </div>

      {/* Active Studio Tab */}
      {tab === "upload" && (
        <UploadEstimator
          voices={voices}
          onJobCreated={handleJobCreated}
          onUpgradeNeeded={() => setTab("billing")}
        />
      )}

      {tab === "billing" && (
        <PricingSection plans={plans} onRequireAuth={() => {}} />
      )}

      {tab === "library" && (
        <div className="space-y-8">
          {jobs.length === 0 ? (
            <div className="rounded-3xl border border-dashed border-white/15 bg-obsidian-900/50 p-12 text-center">
              <Film className="mx-auto h-12 w-12 text-gold-400/70" />
              <p className="mt-4 text-base font-semibold text-white">
                {t("studio_no_videos")}
              </p>
              <button
                type="button"
                onClick={() => setTab("upload")}
                className="mt-5 inline-flex items-center gap-2 rounded-2xl bg-gradient-to-r from-gold-400 to-gold-600 px-6 py-3 text-sm font-extrabold text-obsidian-950"
              >
                <Plus className="h-4 w-4" />
                <span>{t("studio_new")}</span>
              </button>
            </div>
          ) : (
            <>
              {/* Saved Firebase Videos Strip */}
              <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                {jobs.map((job) => {
                  const isSelected = selectedJob?.id === job.id;
                  return (
                    <div
                      key={job.id}
                      onClick={() => setSelectedJobId(job.id)}
                      className={`cursor-pointer rounded-2xl border p-4 transition ${
                        isSelected
                          ? "border-gold-400 bg-gold-500/10 shadow-lg shadow-gold-500/10"
                          : "border-white/10 bg-obsidian-900/80 hover:border-white/25"
                      }`}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0">
                          <div className="truncate font-bold text-white">
                            {job.title}
                          </div>
                          <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-slate-400">
                            <span className="inline-flex items-center gap-1">
                              <Clock className="h-3.5 w-3.5" />
                              {Math.floor(job.duration_seconds / 60)}m{" "}
                              {Math.round(job.duration_seconds % 60)}s
                            </span>
                            {job.dub_audio_url && (
                              <span className="inline-flex items-center gap-1 rounded-full bg-gold-500/15 px-2 py-0.5 text-[10px] font-bold text-gold-300">
                                <Headphones className="h-3 w-3" />
                                Ijambo Auto-Dub
                              </span>
                            )}
                          </div>
                        </div>

                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            void handleDeleteJob(job.id);
                          }}
                          className="rounded-lg p-1.5 text-slate-500 hover:bg-red-500/15 hover:text-red-300"
                        >
                          <Trash2 className="h-4 w-4" />
                        </button>
                      </div>

                      <div className="mt-3 flex items-center justify-between text-xs">
                        {job.stage === "ready" ? (
                          <span className="inline-flex items-center gap-1 font-semibold text-emerald-300">
                            <CheckCircle2 className="h-3.5 w-3.5" />
                            Ready · {job.cues.length} cues
                          </span>
                        ) : job.stage === "failed" ? (
                          <span className="font-semibold text-red-400">Failed</span>
                        ) : (
                          <span className="inline-flex items-center gap-1 font-semibold text-gold-300">
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                            {job.progress}% · {job.stage}
                          </span>
                        )}
                        <span className="text-slate-500">
                          {job.expires_at
                            ? `${Math.max(
                                0,
                                Math.round(
                                  (new Date(job.expires_at).getTime() - Date.now()) /
                                    3_600_000
                                )
                              )}h left · `
                            : ""}
                          {job.credits_charged} cr
                        </span>
                      </div>
                    </div>
                  );
                })}
              </div>

              {/* Active Selected Job View */}
              {selectedJob && (
                <div className="space-y-6">
                  {selectedJob.stage !== "ready" && (
                    <ProcessingProgress
                      job={selectedJob}
                      onJobUpdated={handleJobUpdated}
                    />
                  )}
                  {selectedJob.stage === "ready" && (
                    <ReviewEditor
                      job={selectedJob}
                      voices={voices}
                      onJobUpdated={handleJobUpdated}
                    />
                  )}
                </div>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
}
