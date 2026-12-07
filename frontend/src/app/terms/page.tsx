import Link from "next/link";

export const metadata = {
  title: "Terms of Service — Ijambo Studio",
  description: "Terms of Service for Ijambo Studio sermon subtitling, Auto-Dub, and YouTube publishing.",
};

export default function TermsOfServicePage() {
  return (
    <main className="mx-auto max-w-3xl px-6 py-16 text-slate-200 space-y-6">
      <Link
        href="/"
        className="inline-flex items-center gap-2 text-xs font-bold text-gold-400 hover:underline"
      >
        ← Back to Ijambo Studio
      </Link>
      <h1 className="font-display text-3xl font-extrabold text-white">
        Terms of Service
      </h1>
      <p className="text-xs text-slate-400">Last updated: December 7, 2026</p>

      <section className="space-y-3 text-sm leading-relaxed text-slate-300">
        <h2 className="text-lg font-bold text-white">1. Service Overview</h2>
        <p>
          Ijambo Studio provides speech-to-text transcription, multilingual subtitling (Kinyarwanda, French, and English), Ijambo Auto-Dub English voiceover for Kinyarwanda speech, MP4/.SRT export, and optional direct YouTube publishing.
        </p>

        <h2 className="text-lg font-bold text-white">2. User Content &amp; Rights</h2>
        <p>
          You retain full ownership of all videos, audio, and subtitles you upload or generate. You confirm that you hold the necessary rights or ministry permission to process and publish any video you upload.
        </p>

        <h2 className="text-lg font-bold text-white">3. 24-Hour File Retention</h2>
        <p>
          User-uploaded videos and generated dubs are retained on your account for 24 hours after processing and then automatically deleted. You are responsible for downloading your files or publishing them to YouTube within that 24-hour window.
        </p>

        <h2 className="text-lg font-bold text-white">4. Billing &amp; Credits</h2>
        <p>
          Paid plans renew monthly via Stripe and may be canceled anytime from the billing portal. Credits charged for jobs that fail due to a processing error are refunded automatically.
        </p>

        <h2 className="text-lg font-bold text-white">5. YouTube Integration</h2>
        <p>
          Using the optional direct YouTube upload feature is also subject to the{" "}
          <a
            href="https://www.youtube.com/t/terms"
            target="_blank"
            rel="noreferrer"
            className="text-gold-400 underline"
          >
            YouTube Terms of Service
          </a>
          .
        </p>

        <h2 className="text-lg font-bold text-white">6. Contact</h2>
        <p>
          Questions? Email{" "}
          <a href="mailto:ak.hansson88@gmail.com" className="text-gold-400 underline">
            ak.hansson88@gmail.com
          </a>
          .
        </p>
      </section>
    </main>
  );
}
