"use client";

import React from "react";
import { Coins, Globe, LogOut, Sparkles, Video } from "lucide-react";
import { useAuth } from "./AuthContext";
import { useLanguage } from "./LanguageContext";
import type { Language } from "@/lib/types";

interface NavbarProps {
  activeView: "landing" | "studio";
  onNavigate: (view: "landing" | "studio") => void;
  onOpenAuth: (mode: "signin" | "signup") => void;
}

const LANGS: { code: Language; label: string }[] = [
  { code: "rw", label: "RW" },
  { code: "en", label: "EN" },
  { code: "fr", label: "FR" },
];

export function Navbar({ activeView, onNavigate, onOpenAuth }: NavbarProps) {
  const { lang, setLang, t } = useLanguage();
  const { firebaseUser, profile, signOut } = useAuth();

  return (
    <header className="sticky top-0 z-40 border-b border-white/10 bg-obsidian-950/85 backdrop-blur-xl">
      <div className="mx-auto flex max-w-7xl items-center justify-between px-4 py-3.5 sm:px-6 lg:px-8">
        <button
          type="button"
          onClick={() => onNavigate("landing")}
          className="flex items-center gap-3 text-left group"
        >
          <div className="relative h-10 w-10 overflow-hidden rounded-xl border border-gold-500/40 bg-obsidian-900 shadow-lg shadow-gold-500/10 flex items-center justify-center">
            <img
              src="/logo.png"
              alt="Ijambo Studio logo"
              className="h-full w-full object-cover"
              onError={(e) => {
                (e.currentTarget as HTMLImageElement).style.display = "none";
              }}
            />
            <Sparkles className="h-5 w-5 text-gold-400 absolute pointer-events-none opacity-0" />
          </div>
          <div>
            <div className="font-display text-lg font-bold tracking-tight text-white group-hover:text-gold-300 transition">
              {t("brand")}
            </div>
            <div className="hidden sm:block text-[11px] font-medium text-slate-400">
              {t("motto")}
            </div>
          </div>
        </button>

        {activeView === "landing" && (
          <nav className="hidden md:flex items-center gap-7 text-sm font-medium text-slate-300">
            <a href="#promo" className="hover:text-gold-300 transition">
              {t("promo_eyebrow")}
            </a>
            <a href="#live-demo" className="hover:text-gold-300 transition">
              {t("nav_demo")}
            </a>
            <a href="#how-it-works" className="hover:text-gold-300 transition">
              {t("nav_how")}
            </a>
            <a href="#pricing" className="hover:text-gold-300 transition">
              {t("nav_pricing")}
            </a>
          </nav>
        )}

        <div className="flex items-center gap-2.5 sm:gap-3">
          {/* Trilingual Switcher: RW / EN / FR */}
          <div
            className="flex items-center rounded-full border border-white/10 bg-obsidian-900 p-0.5"
            aria-label="Language switcher"
          >
            <Globe className="ml-2 mr-1 h-3.5 w-3.5 text-gold-400 hidden sm:block" />
            {LANGS.map((item) => (
              <button
                key={item.code}
                type="button"
                onClick={() => setLang(item.code)}
                className={`rounded-full px-2.5 py-1 text-xs font-semibold transition ${
                  lang === item.code
                    ? "bg-gold-500 text-obsidian-950 shadow-sm"
                    : "text-slate-300 hover:text-white"
                }`}
              >
                {item.label}
              </button>
            ))}
          </div>

          {firebaseUser ? (
            <>
              {profile && (
                <div className="hidden sm:flex items-center gap-1.5 rounded-full border border-gold-500/30 bg-gold-500/10 px-3 py-1.5 text-xs font-semibold text-gold-300">
                  <Coins className="h-3.5 w-3.5" />
                  <span>
                    {profile.credits_balance} {t("nav_credits")}
                  </span>
                </div>
              )}

              <button
                type="button"
                onClick={() =>
                  onNavigate(activeView === "studio" ? "landing" : "studio")
                }
                className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-gold-400 to-gold-600 px-3.5 py-2 text-xs sm:text-sm font-bold text-obsidian-950 shadow-lg shadow-gold-500/20 hover:brightness-110 transition"
              >
                <Video className="h-4 w-4" />
                <span>{activeView === "studio" ? t("brand") : t("nav_studio")}</span>
              </button>

              <button
                type="button"
                onClick={() => void signOut()}
                title={t("nav_signout")}
                className="rounded-xl border border-white/10 bg-obsidian-900 p-2 text-slate-300 hover:border-red-400/40 hover:text-red-300 transition"
              >
                <LogOut className="h-4 w-4" />
              </button>
            </>
          ) : (
            <>
              <button
                type="button"
                onClick={() => onOpenAuth("signin")}
                className="hidden sm:inline-flex rounded-xl border border-white/15 px-3.5 py-2 text-sm font-semibold text-slate-200 hover:border-gold-400/50 hover:text-white transition"
              >
                {t("nav_signin")}
              </button>
              <button
                type="button"
                onClick={() => onOpenAuth("signup")}
                className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-gold-400 to-gold-600 px-3.5 py-2 text-xs sm:text-sm font-bold text-obsidian-950 shadow-lg shadow-gold-500/25 hover:brightness-110 transition"
              >
                <span>{t("nav_start_free")}</span>
              </button>
            </>
          )}
        </div>
      </div>
    </header>
  );
}
