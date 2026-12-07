import Link from "next/link";

export const metadata = {
  title: "Privacy Policy — Ijambo Studio",
  description: "Privacy Policy and Google/YouTube API data handling for Ijambo Studio.",
};

export default function PrivacyPolicyPage() {
  return (
    <main className="mx-auto max-w-3xl px-6 py-16 text-slate-200 space-y-6">
      <Link
        href="/"
        className="inline-flex items-center gap-2 text-xs font-bold text-gold-400 hover:underline"
      >
        ← Back to Ijambo Studio
      </Link>
      <h1 className="font-display text-3xl font-extrabold text-white">
        Privacy Policy
      </h1>
      <p className="text-xs text-slate-400">Last updated: December 7, 2026</p>

      <section className="space-y-3 text-sm leading-relaxed text-slate-300">
        <h2 className="text-lg font-bold text-white">1. Information We Collect</h2>
        <p>
          Ijambo Studio collects the email address and basic profile information you provide when creating an account, along with the sermon videos, audio, and subtitle edits you upload or import from Google Drive for transcription, translation, and Ijambo Auto-Dub processing.
        </p>

        <h2 className="text-lg font-bold text-white">2. Temporary 24-Hour Video Storage</h2>
        <p>
          Uploaded videos, generated Ijambo Auto-Dub audio tracks, and subtitle files on user accounts are stored temporarily for <strong>24 hours</strong> so you can review, download MP4/.SRT files to your computer, or publish directly to YouTube. After 24 hours, user media files are automatically deleted from our storage.
        </p>

        <h2 className="text-lg font-bold text-white">3. Google &amp; YouTube API Services</h2>
        <p>
          If you choose to connect your YouTube account, Ijambo Studio requests only the YouTube permissions needed to list your channel name and upload your processed video and .SRT caption tracks when you explicitly click &ldquo;Upload to YouTube.&rdquo; We never upload, modify, or delete videos without your direct action, and you can disconnect your YouTube account at any time inside Studio or via your Google Account permissions page.
        </p>
        <p>
          Ijambo Studio&apos;s use and transfer of information received from Google APIs adheres to the{" "}
          <a
            href="https://developers.google.com/terms/api-services-user-data-policy"
            target="_blank"
            rel="noreferrer"
            className="text-gold-400 underline"
          >
            Google API Services User Data Policy
          </a>
          , including the Limited Use requirements.
        </p>

        <h2 className="text-lg font-bold text-white">4. Payments</h2>
        <p>
          Subscription payments are processed securely by Stripe. Ijambo Studio does not store your payment card numbers.
        </p>

        <h2 className="text-lg font-bold text-white">5. Contact</h2>
        <p>
          For privacy questions or data deletion requests, contact{" "}
          <a href="mailto:ak.hansson88@gmail.com" className="text-gold-400 underline">
            ak.hansson88@gmail.com
          </a>
          .
        </p>
      </section>
    </main>
  );
}
