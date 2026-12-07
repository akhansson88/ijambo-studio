"use client";

import React, { useEffect, useState } from "react";
import { CheckCircle2 } from "lucide-react";
import { fetchPlans, fetchPublicDemo } from "@/lib/api";
import type { GeminiVoice, PlanTier, SermonJob } from "@/lib/types";
import { useAuth } from "@/components/AuthContext";
import { AuthModal } from "@/components/AuthModal";
import { LandingPage } from "@/components/LandingPage";
import { Navbar } from "@/components/Navbar";
import { StudioDashboard } from "@/components/StudioDashboard";

export default function HomePage() {
  const { firebaseUser, refreshAccount } = useAuth();
  const [view, setView] = useState<"landing" | "studio">("landing");
  const [authModalOpen, setAuthModalOpen] = useState(false);
  const [authMode, setAuthMode] = useState<"signin" | "signup">("signup");

  const [plans, setPlans] = useState<PlanTier[]>([]);
  const [voices, setVoices] = useState<GeminiVoice[]>([]);
  const [demoJob, setDemoJob] = useState<SermonJob | null>(null);
  const [checkoutBanner, setCheckoutBanner] = useState<string>("");

  useEffect(() => {
    void fetchPlans()
      .then((data) => {
        setPlans(data.plans || []);
        setVoices(data.voices || []);
      })
      .catch(() => {});

    void fetchPublicDemo()
      .then((data) => {
        if (data.demo) setDemoJob(data.demo);
      })
      .catch(() => {});

    if (typeof window !== "undefined") {
      const qs = new URLSearchParams(window.location.search);
      const status = qs.get("checkout");
      if (status === "success") {
        setCheckoutBanner(
          "Subscription active! Your monthly credits have been added to your account."
        );
        setView("studio");
        void refreshAccount();
      }
    }
  }, [refreshAccount]);

  const openAuth = (mode: "signin" | "signup") => {
    setAuthMode(mode);
    setAuthModalOpen(true);
  };

  return (
    <div className="min-h-screen bg-obsidian-950">
      <Navbar
        activeView={view}
        onNavigate={(next) => {
          if (next === "studio" && !firebaseUser) {
            openAuth("signin");
            return;
          }
          setView(next);
        }}
        onOpenAuth={openAuth}
      />

      {checkoutBanner && (
        <div className="border-b border-emerald-500/30 bg-emerald-500/15 px-4 py-3 text-center text-sm font-semibold text-emerald-200 flex items-center justify-center gap-2">
          <CheckCircle2 className="h-4 w-4" />
          <span>{checkoutBanner}</span>
        </div>
      )}

      {view === "studio" && firebaseUser ? (
        <StudioDashboard plans={plans} voices={voices} />
      ) : (
        <LandingPage
          plans={plans}
          voices={voices}
          demoJob={demoJob}
          onStartFree={() => openAuth("signup")}
          onOpenStudio={() => setView("studio")}
        />
      )}

      <AuthModal
        open={authModalOpen}
        initialMode={authMode}
        onClose={() => setAuthModalOpen(false)}
        onSuccess={() => setView("studio")}
      />
    </div>
  );
}
