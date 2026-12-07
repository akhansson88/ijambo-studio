"use client";

import React, { useState } from "react";
import { Check, Crown, ShieldCheck, Sparkles, Zap } from "lucide-react";
import { createCheckoutApi } from "@/lib/api";
import type { PlanTier } from "@/lib/types";
import { useAuth } from "./AuthContext";
import { useLanguage } from "./LanguageContext";

interface PricingSectionProps {
  plans: PlanTier[];
  onRequireAuth: () => void;
}

const DEFAULT_PLANS: PlanTier[] = [
  {
    id: "starter",
    name: "Evangelist",
    price_usd_monthly: 9,
    monthly_credits: 120,
    stripe_price_id: "",
    approx_sermon_hours: "~2 hrs standard / 4 hrs economy",
    popular: false,
    features: {
      en: [
        "120 credits every month (up to 2 hrs of sermons)",
        "Kinyarwanda, French & English subtitles (FR/EN never dubbed)",
        "Dual YouTube-ready .SRT exports + MP4 download",
        "Ijambo Auto-Dub English voice for Kinyarwanda speech",
        "Direct YouTube upload + 24-hour download window",
      ],
      rw: [
        "Amanota 120 buri kwezi (amasaha ~2 y'inyigisho)",
        "Inyandiko z'Ikinyarwanda, Igifaransa n'Icyongereza (FR/EN ntizihindurwa ijwi)",
        "Amadosiye 2 ya YouTube .SRT + gukuramo videwo MP4",
        "Ijambo Auto-Dub ihindura Ikinyarwanda gusa mu Cyongereza",
        "Kohereza kuri YouTube ako kanya + amasaha 24 yo gukuramo videwo",
      ],
      fr: [
        "120 crédits par mois (~2 h de prédications)",
        "Sous-titres Kinyarwanda, Français & Anglais (FR/EN jamais doublés)",
        "2 fichiers YouTube .SRT + téléchargement vidéo MP4",
        "Ijambo Auto-Dub en anglais sur le Kinyarwanda uniquement",
        "Publication directe YouTube + téléchargement pendant 24 h",
      ],
    },
  },
  {
    id: "ministry",
    name: "Ministry",
    price_usd_monthly: 29,
    monthly_credits: 450,
    stripe_price_id: "",
    approx_sermon_hours: "~7.5 hrs standard / 15 hrs economy",
    popular: true,
    features: {
      en: [
        "450 credits every month (every Sunday + midweek service)",
        "Everything in Evangelist + priority fast processing",
        "Custom church & pastor biblical glossary",
        "All 5 Ijambo Auto-Dub English voices",
        "Direct YouTube publish (with or without Auto-Dub + .SRT)",
      ],
      rw: [
        "Amanota 450 buri kwezi (amateraniro ya buri cyumweru yose)",
        "Ibiri muri Evangelist byose + kwihutisha",
        "Inkoranyamagambo y'itorero n'amazina y'abapasiteri",
        "Amajwi 5 yose ya Ijambo Auto-Dub mu Cyongereza",
        "Kohereza kuri YouTube (hamwe na Auto-Dub cyangwa ijwi ry'umwimerere + .SRT)",
      ],
      fr: [
        "450 crédits par mois (chaque culte du dimanche + semaine)",
        "Tout d'Evangelist + traitement rapide prioritaire",
        "Glossaire biblique & noms de pasteurs personnalisés",
        "Les 5 voix anglaises Ijambo Auto-Dub",
        "Publication directe YouTube (avec ou sans Auto-Dub + .SRT)",
      ],
    },
  },
  {
    id: "broadcast",
    name: "Broadcast",
    price_usd_monthly: 79,
    monthly_credits: 1500,
    stripe_price_id: "",
    approx_sermon_hours: "~25 hrs standard / 50 hrs economy",
    popular: false,
    features: {
      en: [
        "1,500 credits every month (conferences, TV & revivals)",
        "Multi-campus & full-length sermon MP4 exports",
        "Priority transcription + Ijambo Auto-Dub queue",
        "Unlimited cue edits, re-translations & dub regenerations",
        "Direct YouTube publishing + 24h auto-cleaned workspace",
      ],
      rw: [
        "Amanota 1,500 buri kwezi (ibiterane, TV n'amatorero manini)",
        "Gukuramo amavidewo maremare ya MP4 n'inyandiko .SRT",
        "Kwakirwa mbere mu guhindura no gukora Ijambo Auto-Dub",
        "Guhindura no kuvugurura inyandiko nta mupaka",
        "Kohereza kuri YouTube ako kanya + amasaha 24 yo kubika",
      ],
      fr: [
        "1 500 crédits par mois (conférences, TV & croisades)",
        "Exports MP4 complets pour conférences et cultes longs",
        "File prioritaire transcription + Ijambo Auto-Dub",
        "Éditions, retraductions et régénérations illimitées",
        "Publication directe YouTube + espace nettoyé après 24 h",
      ],
    },
  },
];

export function PricingSection({ plans, onRequireAuth }: PricingSectionProps) {
  const { lang, t } = useLanguage();
  const { firebaseUser, profile, idToken } = useAuth();
  const [loadingPlan, setLoadingPlan] = useState<string | null>(null);
  const [error, setError] = useState("");

  const displayPlans = plans.length > 0 ? plans : DEFAULT_PLANS;

  const handleSubscribe = async (planId: string) => {
    if (!firebaseUser || !idToken) {
      onRequireAuth();
      return;
    }
    setError("");
    setLoadingPlan(planId);
    try {
      const { checkout_url } = await createCheckoutApi(idToken, planId);
      window.location.href = checkout_url;
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not open Stripe Checkout");
      setLoadingPlan(null);
    }
  };

  return (
    <section id="pricing" className="relative py-24 px-4 sm:px-6 lg:px-8">
      <div className="mx-auto max-w-7xl">
        <div className="mx-auto max-w-3xl text-center">
          <div className="inline-flex items-center gap-2 rounded-full border border-gold-500/30 bg-gold-500/10 px-4 py-1.5 text-xs font-bold uppercase tracking-wider text-gold-300">
            <Crown className="h-3.5 w-3.5" />
            <span>{t("pricing_eyebrow")}</span>
          </div>
          <h2 className="mt-4 font-display text-3xl font-extrabold tracking-tight text-white sm:text-5xl">
            {t("pricing_title")}
          </h2>
          <p className="mt-4 text-base text-slate-300 leading-relaxed">
            {t("pricing_sub")}
          </p>
        </div>

        {error && (
          <div className="mx-auto mt-6 max-w-xl rounded-xl border border-red-500/40 bg-red-500/10 p-3.5 text-center text-sm text-red-300">
            {error}
          </div>
        )}

        <div className="mt-14 grid gap-7 lg:grid-cols-3">
          {displayPlans.map((plan) => {
            const isCurrent =
              profile?.plan === plan.id && profile?.subscription_status === "active";
            const features = plan.features?.[lang] || plan.features?.en || [];

            return (
              <div
                key={plan.id}
                className={`relative flex flex-col rounded-3xl p-8 transition ${
                  plan.popular
                    ? "border-2 border-gold-400 bg-gradient-to-b from-obsidian-800 via-obsidian-900 to-obsidian-950 shadow-2xl shadow-gold-500/15 scale-[1.02]"
                    : "border border-white/10 bg-obsidian-900/80 hover:border-gold-500/40"
                }`}
              >
                {plan.popular && (
                  <div className="absolute -top-4 left-1/2 -translate-x-1/2 inline-flex items-center gap-1.5 rounded-full bg-gradient-to-r from-gold-400 to-gold-500 px-4 py-1 text-xs font-extrabold uppercase tracking-wide text-obsidian-950 shadow-lg">
                    <Sparkles className="h-3.5 w-3.5" />
                    <span>{t("pricing_popular")}</span>
                  </div>
                )}

                <div className="flex items-center justify-between">
                  <h3 className="font-display text-2xl font-bold text-white">
                    {plan.name}
                  </h3>
                  <span className="rounded-full border border-gold-500/30 bg-gold-500/10 px-3 py-1 text-xs font-bold text-gold-300">
                    {plan.monthly_credits.toLocaleString()} {t("pricing_credits_mo")}
                  </span>
                </div>

                <div className="mt-5 flex items-baseline gap-1.5">
                  <span className="font-display text-5xl font-extrabold text-white">
                    ${plan.price_usd_monthly}
                  </span>
                  <span className="text-sm font-medium text-slate-400">
                    {t("pricing_per_month")}
                  </span>
                </div>
                <p className="mt-1.5 text-xs font-medium text-gold-300/90">
                  {plan.approx_sermon_hours}
                </p>

                <ul className="mt-7 flex-1 space-y-3.5">
                  {features.map((feat, idx) => (
                    <li key={idx} className="flex items-start gap-2.5 text-sm text-slate-200">
                      <Check className="mt-0.5 h-4 w-4 shrink-0 text-gold-400" />
                      <span>{feat}</span>
                    </li>
                  ))}
                </ul>

                <button
                  type="button"
                  disabled={isCurrent || loadingPlan === plan.id}
                  onClick={() => void handleSubscribe(plan.id)}
                  className={`mt-8 flex w-full items-center justify-center gap-2 rounded-2xl py-3.5 text-sm font-bold transition ${
                    isCurrent
                      ? "border border-emerald-400/40 bg-emerald-500/15 text-emerald-300 cursor-default"
                      : plan.popular
                      ? "bg-gradient-to-r from-gold-400 to-gold-600 text-obsidian-950 shadow-lg shadow-gold-500/25 hover:brightness-110"
                      : "border border-gold-500/40 bg-obsidian-800 text-white hover:bg-gold-500 hover:text-obsidian-950"
                  }`}
                >
                  <Zap className="h-4 w-4" />
                  <span>
                    {loadingPlan === plan.id
                      ? "Redirecting to Stripe..."
                      : isCurrent
                      ? t("pricing_current")
                      : t("pricing_cta")}
                  </span>
                </button>
              </div>
            );
          })}
        </div>

        <div className="mt-8 flex items-center justify-center gap-2 text-center text-xs font-medium text-slate-400">
          <ShieldCheck className="h-4 w-4 text-emerald-400" />
          <span>{t("pricing_guarantee")}</span>
        </div>
      </div>
    </section>
  );
}
