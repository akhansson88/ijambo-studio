"use client";

import React, { useState } from "react";
import {
  ArrowRight,
  CheckCircle2,
  Film,
  Globe2,
  Headphones,
  Languages,
  Music,
  Play,
  ShieldCheck,
  Sparkles,
  TrendingUp,
  XCircle,
} from "lucide-react";
import type { GeminiVoice, PlanTier, SermonJob } from "@/lib/types";
import { useAuth } from "./AuthContext";
import { useLanguage } from "./LanguageContext";
import { PricingSection } from "./PricingSection";
import { ReviewEditor } from "./ReviewEditor";

interface LandingPageProps {
  plans: PlanTier[];
  voices: GeminiVoice[];
  demoJob: SermonJob | null;
  demoJobs?: SermonJob[];
  onStartFree: () => void;
  onOpenStudio: () => void;
}

export function LandingPage({
  plans,
  voices,
  demoJob,
  demoJobs = [],
  onStartFree,
  onOpenStudio,
}: LandingPageProps) {
  const { t } = useLanguage();
  const { firebaseUser } = useAuth();
  const [sermonsPerMonth, setSermonsPerMonth] = useState(6);
  const allDemos = demoJobs.length > 0 ? demoJobs : demoJob ? [demoJob] : [];
  const [selectedDemoId, setSelectedDemoId] = useState<string>("");
  const activeDemo =
    allDemos.find((d) => d.id === selectedDemoId) || allDemos[0] || null;

  // Interactive Ministry ROI math (anchoring $220 avg freelance translator vs $29 Ministry plan)
  const freelanceCost = sermonsPerMonth * 220;
  const ijamboPlanCost = sermonsPerMonth <= 2 ? 9 : sermonsPerMonth <= 8 ? 29 : 79;
  const monthlySavings = Math.max(0, freelanceCost - ijamboPlanCost);
  const volunteerHoursSaved = sermonsPerMonth * 7;
  const projectedGlobalReach = sermonsPerMonth * 3200;

  return (
    <div className="relative overflow-hidden">
      {/* Ambient Hero Glows */}
      <div className="pointer-events-none absolute -top-40 left-1/2 -z-10 h-[560px] w-[920px] -translate-x-1/2 rounded-full bg-gold-500/15 blur-[130px]" />

      {/* 1. HERO SECTION */}
      <section className="mx-auto max-w-7xl px-4 pb-20 pt-16 sm:px-6 lg:px-8 lg:pt-24">
        <div className="mx-auto max-w-4xl text-center">
          <div className="inline-flex items-center gap-2 rounded-full border border-gold-500/35 bg-gold-500/10 px-4 py-1.5 text-xs font-bold text-gold-300 shadow-sm">
            <Globe2 className="h-3.5 w-3.5" />
            <span>{t("hero_badge")}</span>
          </div>

          <h1 className="mt-6 font-display text-4xl font-extrabold tracking-tight text-white sm:text-6xl leading-[1.08]">
            {t("hero_title_1")}{" "}
            <span className="bg-gradient-to-r from-gold-300 via-gold-400 to-amber-500 bg-clip-text text-transparent">
              {t("hero_title_2")}
            </span>
          </h1>

          <p className="mx-auto mt-6 max-w-3xl text-base sm:text-lg text-slate-300 leading-relaxed">
            {t("hero_subtitle")}
          </p>

          <div className="mt-9 flex flex-wrap items-center justify-center gap-4">
            <button
              type="button"
              onClick={firebaseUser ? onOpenStudio : onStartFree}
              className="inline-flex items-center gap-2.5 rounded-2xl bg-gradient-to-r from-gold-400 to-gold-600 px-7 py-4 text-base font-extrabold text-obsidian-950 shadow-xl shadow-gold-500/25 hover:brightness-110 transition"
            >
              <Sparkles className="h-5 w-5" />
              <span>{firebaseUser ? t("nav_studio") : t("hero_cta_primary")}</span>
              <ArrowRight className="h-4 w-4" />
            </button>

            <a
              href="#live-demo"
              className="inline-flex items-center gap-2 rounded-2xl border border-white/15 bg-obsidian-900/90 px-6 py-4 text-base font-bold text-white hover:border-gold-400/50 hover:bg-obsidian-800 transition"
            >
              <Play className="h-4 w-4 text-gold-400" />
              <span>{t("hero_cta_secondary")}</span>
            </a>
          </div>

          <div className="mt-8 flex flex-wrap items-center justify-center gap-x-8 gap-y-2 text-xs font-medium text-slate-400">
            <span className="inline-flex items-center gap-1.5">
              <CheckCircle2 className="h-4 w-4 text-emerald-400" />
              {t("hero_trust_1")}
            </span>
            <span className="inline-flex items-center gap-1.5">
              <CheckCircle2 className="h-4 w-4 text-emerald-400" />
              {t("hero_trust_2")}
            </span>
            <span className="inline-flex items-center gap-1.5">
              <CheckCircle2 className="h-4 w-4 text-emerald-400" />
              {t("hero_trust_3")}
            </span>
          </div>
        </div>
      </section>

      {/* 2. 60-SECOND CINEMATIC PROMO FILM */}
      <section id="promo" className="mx-auto max-w-6xl px-4 pb-24 sm:px-6 lg:px-8">
        <div className="rounded-3xl border border-gold-500/30 bg-obsidian-900/80 p-5 sm:p-8 shadow-2xl">
          <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
            <div className="max-w-2xl">
              <div className="inline-flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-gold-400">
                <Film className="h-4 w-4" />
                <span>{t("promo_eyebrow")}</span>
              </div>
              <h2 className="mt-1.5 font-display text-2xl sm:text-3xl font-extrabold text-white">
                {t("promo_title")}
              </h2>
              <p className="mt-2 text-sm text-slate-300">{t("promo_subtitle")}</p>
            </div>
            <button
              type="button"
              onClick={firebaseUser ? onOpenStudio : onStartFree}
              className="rounded-xl border border-gold-400/40 bg-gold-500/15 px-4 py-2.5 text-xs font-bold text-gold-200 hover:bg-gold-500 hover:text-obsidian-950 transition"
            >
              {t("nav_start_free")}
            </button>
          </div>

          <div className="overflow-hidden rounded-2xl border border-white/10 bg-black shadow-2xl">
            <video
              src="/ijambo-promo.mp4"
              controls
              playsInline
              preload="metadata"
              poster="/logo.png"
              className="aspect-video w-full object-cover"
            />
          </div>
        </div>
      </section>

      {/* 3. REAL LIVE INTERACTIVE SERMON DEMO (CHRIS MUGISHA VIDEO) */}
      <section
        id="live-demo"
        className="border-y border-white/10 bg-obsidian-900/40 py-24 px-4 sm:px-6 lg:px-8"
      >
        <div className="mx-auto max-w-7xl">
          <div className="mx-auto max-w-3xl text-center mb-12">
            <div className="inline-flex items-center gap-2 rounded-full border border-emerald-400/30 bg-emerald-500/10 px-4 py-1 text-xs font-bold uppercase tracking-wider text-emerald-300">
              <Sparkles className="h-3.5 w-3.5" />
              <span>{t("demo_eyebrow")}</span>
            </div>
            <h2 className="mt-3 font-display text-3xl sm:text-4xl font-extrabold text-white">
              {t("demo_title")}
            </h2>
            <p className="mt-3 text-sm sm:text-base text-slate-300">
              {t("demo_subtitle")}
            </p>
            <div className="mt-5 flex flex-wrap justify-center gap-2.5 text-xs font-semibold">
              <span className="inline-flex items-center gap-1.5 rounded-full border border-white/10 bg-obsidian-950 px-3 py-1.5 text-gold-300">
                <Music className="h-3.5 w-3.5" /> {t("demo_badge_music")}
              </span>
              <span className="inline-flex items-center gap-1.5 rounded-full border border-white/10 bg-obsidian-950 px-3 py-1.5 text-emerald-300">
                <Languages className="h-3.5 w-3.5" /> {t("demo_badge_lang")}
              </span>
              <span className="inline-flex items-center gap-1.5 rounded-full border border-white/10 bg-obsidian-950 px-3 py-1.5 text-sky-300">
                <Headphones className="h-3.5 w-3.5" /> {t("demo_badge_dub")}
              </span>
            </div>
          </div>

          {allDemos.length > 1 && (
            <div className="mb-7 flex flex-wrap items-center justify-center gap-3">
              {allDemos.map((d) => {
                const isSelected = activeDemo?.id === d.id;
                return (
                  <button
                    key={d.id}
                    type="button"
                    onClick={() => setSelectedDemoId(d.id)}
                    className={`flex items-center gap-2.5 rounded-2xl border px-4 py-2.5 text-left text-xs font-bold transition ${
                      isSelected
                        ? "border-gold-400 bg-gold-500/15 text-white shadow-lg shadow-gold-500/15"
                        : "border-white/10 bg-obsidian-950/80 text-slate-300 hover:border-gold-500/40 hover:text-white"
                    }`}
                  >
                    <Play
                      className={`h-3.5 w-3.5 shrink-0 ${
                        isSelected ? "text-gold-400" : "text-slate-500"
                      }`}
                    />
                    <span className="max-w-[280px] truncate">{d.title}</span>
                    <span className="rounded-full bg-white/10 px-2 py-0.5 text-[10px] font-mono text-gold-300">
                      {d.cues?.length || 0} cues
                    </span>
                  </button>
                );
              })}
            </div>
          )}

          {activeDemo ? (
            <ReviewEditor job={activeDemo} voices={voices} readOnlyDemo />
          ) : (
            <div className="rounded-3xl border border-gold-500/25 bg-obsidian-950/70 p-10 text-center">
              <p className="text-sm text-slate-300">
                Live processed sermon examples load directly from our studio. Sign in to process your own Kinyarwanda, French &amp; English sermon now!
              </p>
            </div>
          )}
        </div>
      </section>

      {/* 4. VALUE ANCHORING COMPARISON + ROI CALCULATOR */}
      <section className="mx-auto max-w-7xl px-4 py-24 sm:px-6 lg:px-8">
        <div className="mx-auto max-w-3xl text-center">
          <div className="text-xs font-bold uppercase tracking-wider text-gold-400">
            {t("hook_eyebrow")}
          </div>
          <h2 className="mt-2 font-display text-3xl sm:text-4xl font-extrabold text-white">
            {t("hook_title")}
          </h2>
          <p className="mt-3 text-slate-300">{t("hook_sub")}</p>
        </div>

        <div className="mt-12 grid gap-6 lg:grid-cols-2">
          {/* Old Way */}
          <div className="rounded-3xl border border-white/10 bg-obsidian-900/60 p-8">
            <div className="text-xs font-bold uppercase tracking-wider text-slate-400">
              The Old Way
            </div>
            <h3 className="mt-1 font-display text-2xl font-bold text-slate-200">
              {t("compare_old_title")}
            </h3>
            <div className="mt-2 text-3xl font-extrabold text-red-400">
              {t("compare_old_price")}
            </div>
            <ul className="mt-6 space-y-3 text-sm text-slate-400">
              {[1, 2, 3, 4].map((n) => (
                <li key={n} className="flex items-start gap-2.5">
                  <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-red-400/80" />
                  <span>{t(`compare_old_${n}`)}</span>
                </li>
              ))}
            </ul>
          </div>

          {/* Ijambo Studio Way */}
          <div className="rounded-3xl border-2 border-gold-400/70 bg-gradient-to-br from-obsidian-800 via-obsidian-900 to-obsidian-950 p-8 shadow-2xl shadow-gold-500/10">
            <div className="text-xs font-bold uppercase tracking-wider text-gold-300">
              The Ijambo Studio Way
            </div>
            <h3 className="mt-1 font-display text-2xl font-bold text-white">
              {t("compare_new_title")}
            </h3>
            <div className="mt-2 text-3xl font-extrabold text-emerald-400">
              {t("compare_new_price")}
            </div>
            <ul className="mt-6 space-y-3 text-sm text-slate-100">
              {[1, 2, 3, 4].map((n) => (
                <li key={n} className="flex items-start gap-2.5">
                  <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-gold-400" />
                  <span>{t(`compare_new_${n}`)}</span>
                </li>
              ))}
            </ul>
          </div>
        </div>

        {/* Interactive ROI & Reach Calculator */}
        <div className="mt-10 rounded-3xl border border-gold-500/25 bg-obsidian-900/90 p-7 sm:p-9">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div>
              <div className="inline-flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-gold-400">
                <TrendingUp className="h-4 w-4" />
                <span>{t("calc_eyebrow")}</span>
              </div>
              <h3 className="mt-1 font-display text-2xl font-bold text-white">
                {t("calc_title")}
              </h3>
            </div>
            <div className="rounded-2xl border border-gold-500/30 bg-obsidian-950 px-5 py-2.5 text-center">
              <div className="text-[11px] uppercase text-slate-400">
                {t("calc_sermons_label")}
              </div>
              <div className="font-display text-2xl font-extrabold text-gold-300">
                {sermonsPerMonth} / mo
              </div>
            </div>
          </div>

          <input
            type="range"
            min={1}
            max={20}
            value={sermonsPerMonth}
            onChange={(e) => setSermonsPerMonth(Number(e.target.value))}
            className="mt-6 w-full accent-amber-400"
          />

          <div className="mt-6 grid gap-4 sm:grid-cols-3">
            <div className="rounded-2xl border border-white/10 bg-obsidian-950/80 p-5">
              <div className="text-xs text-slate-400">{t("calc_saved_money")}</div>
              <div className="mt-1 font-display text-3xl font-extrabold text-emerald-400">
                ${monthlySavings.toLocaleString()} / mo
              </div>
            </div>
            <div className="rounded-2xl border border-white/10 bg-obsidian-950/80 p-5">
              <div className="text-xs text-slate-400">{t("calc_saved_hours")}</div>
              <div className="mt-1 font-display text-3xl font-extrabold text-gold-300">
                {volunteerHoursSaved} hrs / mo
              </div>
            </div>
            <div className="rounded-2xl border border-white/10 bg-obsidian-950/80 p-5">
              <div className="text-xs text-slate-400">{t("calc_audience")}</div>
              <div className="mt-1 font-display text-3xl font-extrabold text-sky-300">
                +{projectedGlobalReach.toLocaleString()} views/mo
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* 5. BUILT FOR RWANDANS, BURUNDIANS & KINYAMULENGE SPEAKERS */}
      <section className="border-y border-white/10 bg-obsidian-900/40 py-24 px-4 sm:px-6 lg:px-8">
        <div className="mx-auto max-w-7xl">
          <div className="mx-auto max-w-3xl text-center">
            <div className="text-xs font-bold uppercase tracking-wider text-gold-400">
              {t("audience_eyebrow")}
            </div>
            <h2 className="mt-2 font-display text-3xl sm:text-4xl font-extrabold text-white">
              {t("audience_title")}
            </h2>
          </div>

          <div className="mt-12 grid gap-6 md:grid-cols-3">
            {[1, 2, 3].map((n) => (
              <div
                key={n}
                className="rounded-3xl border border-white/10 bg-obsidian-950/75 p-7 hover:border-gold-500/40 transition"
              >
                <div className="mb-4 inline-flex h-11 w-11 items-center justify-center rounded-2xl bg-gold-500/15 text-gold-400">
                  {n === 1 ? (
                    <Languages className="h-5 w-5" />
                  ) : n === 2 ? (
                    <Globe2 className="h-5 w-5" />
                  ) : (
                    <TrendingUp className="h-5 w-5" />
                  )}
                </div>
                <h3 className="font-display text-xl font-bold text-white">
                  {t(`audience_${n}_t`)}
                </h3>
                <p className="mt-2.5 text-sm leading-relaxed text-slate-300">
                  {t(`audience_${n}_d`)}
                </p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* 6. HOW IT WORKS */}
      <section id="how-it-works" className="mx-auto max-w-7xl px-4 py-24 sm:px-6 lg:px-8">
        <div className="mx-auto max-w-3xl text-center">
          <div className="text-xs font-bold uppercase tracking-wider text-gold-400">
            {t("steps_eyebrow")}
          </div>
          <h2 className="mt-2 font-display text-3xl sm:text-4xl font-extrabold text-white">
            {t("steps_title")}
          </h2>
        </div>

        <div className="mt-12 grid gap-6 md:grid-cols-3">
          {[1, 2, 3].map((n) => (
            <div
              key={n}
              className="rounded-3xl border border-white/10 bg-obsidian-900/80 p-7"
            >
              <div className="mb-3 inline-flex h-10 w-10 items-center justify-center rounded-xl bg-gold-500/15 font-display text-lg font-extrabold text-gold-300">
                0{n}
              </div>
              <h3 className="font-display text-xl font-bold text-white">
                {t(`step_${n}_t`)}
              </h3>
              <p className="mt-2.5 text-sm leading-relaxed text-slate-300">
                {t(`step_${n}_d`)}
              </p>
            </div>
          ))}
        </div>
      </section>

      {/* 7. 3 PROFITABLE STRIPE MRR PLANS */}
      <PricingSection plans={plans} onRequireAuth={onStartFree} />

      {/* 8. FAQ */}
      <section className="mx-auto max-w-4xl px-4 pb-24 sm:px-6 lg:px-8">
        <h2 className="text-center font-display text-3xl font-extrabold text-white mb-10">
          {t("faq_title")}
        </h2>
        <div className="space-y-4">
          {[1, 2, 3, 4].map((n) => (
            <div
              key={n}
              className="rounded-2xl border border-white/10 bg-obsidian-900/80 p-6"
            >
              <h3 className="font-bold text-white">{t(`faq_${n}_q`)}</h3>
              <p className="mt-2 text-sm leading-relaxed text-slate-300">
                {t(`faq_${n}_a`)}
              </p>
            </div>
          ))}
        </div>
      </section>

      {/* FOOTER */}
      <footer className="border-t border-white/10 bg-obsidian-950 py-10 px-4">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 text-xs text-slate-400">
          <div className="flex items-center gap-3">
            <img
              src="/logo.png"
              alt="Ijambo Studio"
              className="h-7 w-7 rounded-lg object-cover border border-gold-500/30"
            />
            <div>
              <strong className="text-white">{t("brand")}</strong> · {t("motto")}
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-4">
            <a href="/privacy" className="hover:text-gold-300 transition">
              Privacy Policy
            </a>
            <a href="/terms" className="hover:text-gold-300 transition">
              Terms of Service
            </a>
            <span className="inline-flex items-center gap-2">
              <ShieldCheck className="h-4 w-4 text-emerald-400" />
              <span>Ijambo Studio · Ijambo Auto-Dub · Built for Churches Worldwide</span>
            </span>
          </div>
        </div>
      </footer>
    </div>
  );
}
