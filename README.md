# Ijambo Studio

> **"Reach out with the word to new audiences."**  
> *Geza Ijambo ku bantu bashya.* · *Portez la Parole vers de nouveaux publics.*

**Ijambo Studio** is a full-stack SaaS web application designed for Rwandan, Burundian, and Kinyarwanda, Kirundi, and Kinyamulenge-speaking churches, pastors, and gospel ministries. It transcribes **ONLY spoken Kinyarwanda** (even over worship pads and background music) via Google Cloud Speech-to-Text V2, translates verified captions into natural sermon English via Gemini, synthesizes optional **Gemini AI English Auto-Dubbing** right inside the web player, stores every member's videos and credits in Firebase, and exports YouTube-ready dual-track `.srt` files (`<filename>_rw.srt` and `<filename>_en.srt`).

---

## Architecture

- **Frontend (`/frontend`):** Next.js (App Router), TypeScript, Tailwind CSS — trilingual marketing + studio UI (**English**, **Kinyarwanda**, **French**), Firebase Auth member accounts, Stripe Checkout & Billing Portal, synchronized dual-track subtitle editor, live HTML5 player with **Gemini Auto-Dubbing ON/OFF** toggle, deployed on **Netlify** with server-side Edge Function password protection.
- **Backend (`/backend`):** Python FastAPI on **Google Cloud Run** with background processing workers and live Server-Sent Events (SSE):
  1. **Audio Prep & Billing Protection:** FFmpeg downmixes strictly to `16 kHz` **mono (`-ac 1`)** FLAC so stereo audio never doubles Speech-to-Text costs. Voice-band conditioning (`highpass`/`lowpass`/`afftdn`/`dynaudnorm`) + **Silero VAD (ONNX)** trims worship music, applause, and silence while preserving exact millisecond original video timestamps.
  2. **Kinyarwanda-Only Transcription:** Google Cloud Speech-to-Text V2 `BatchRecognize` (`chirp_2` / `long`, word-level timestamps, Standard `$0.016/min` and Dynamic Batch `$0.003/min` via `DYNAMIC_BATCHING`). Multi-language detection (`rw-RW` + `en-US`, `fr-FR`, `sw-KE`) drops non-Kinyarwanda segments programmatically. Temporary GCS staging audio is **always deleted** in a `finally` block.
  3. **Cue Segmentation & Timing:** Enforces YouTube readability rules (`<= 42` chars/line, max `2` lines / `84` chars, `1.2s–6.5s` duration, zero timestamp overlaps).
  4. **Two-Pass LLM (Gemini 2.5 Flash / OpenAI optional):**
     - *Pass 1:* Strict Kinyarwanda proofreading (punctuation, apostrophes like `n'abagabo`, biblical terms like *Yesu Kristo*, *Bibiliya*, *Zaburi*, *Umwuka Wera*) and deletion of any non-Kinyarwanda speech, singing, or ASR gibberish.
     - *Pass 2:* 1:1 timestamp-aligned natural sermon English translation.
  5. **Gemini AI Auto-Dubbing:** `gemini-2.5-flash-preview-tts` generates selectable English voices (`Charon`, `Fenrir`, `Kore`, `Aoede`, `Puck`), time-fitted with FFmpeg and stitched into a synced `dub_en.mp3` track stored in Firebase Storage.
  6. **Firebase Persistence & Stripe MRR:** Every member's account, credit balance, credit ledger, saved videos, `.srt` tracks, and dubbed audio live in **Firestore + Firebase Storage**, billed via **3 live Stripe monthly plans** (Evangelist $9/mo · 120 credits, Ministry $29/mo · 450 credits, Broadcast $79/mo · 1,500 credits).

---

## Setup Instructions

### 1. Prerequisites
- **FFmpeg & FFprobe** installed and on `PATH` (`winget install Gyan.FFmpeg` / `apt install ffmpeg` / `brew install ffmpeg`)
- **Python 3.11+** and **Node.js 20+**
- A **Google Cloud + Firebase** project with billing enabled
- A **Stripe** account with 3 recurring monthly prices configured

### 2. Enable Google Cloud APIs & IAM Permissions
Enable the required APIs on your GCP project:
```bash
gcloud services enable \
  speech.googleapis.com \
  storage.googleapis.com \
  firestore.googleapis.com \
  firebase.googleapis.com \
  generativelanguage.googleapis.com \
  run.googleapis.com \
  cloudbuild.googleapis.com \
  artifactregistry.googleapis.com \
  --project=<GCP_PROJECT_ID>
```

Create a dedicated service account and grant minimum required roles:
- `roles/speech.client` (Speech-to-Text User)
- `roles/storage.objectAdmin` (Storage Object Admin on staging & Firebase buckets)
- `roles/datastore.user` (Cloud Firestore User)
- `roles/firebaseauth.admin` (Firebase Auth token verification)

### 3. Local Run Commands

#### Backend
```bash
cd backend
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp ../.env.example .env     # Fill in GCP, Gemini, Firebase & Stripe values
uvicorn app.main:app --reload --port 8080
```

#### Unit Tests
```bash
cd backend
pytest -v
```

#### Frontend
```bash
cd frontend
npm install
npm run dev
```

---

## Uploading `.srt` Files to YouTube Studio
1. Open **YouTube Studio → Subtitles** and select your sermon video.
2. Click **Add Language → Kinyarwanda → Subtitles → Upload file → With timing** and upload `<filename>_rw.srt`.
3. Click **Add Language → English → Subtitles → Upload file → With timing** and upload `<filename>_en.srt`.
