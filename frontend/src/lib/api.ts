import type {
  CostEstimate,
  GeminiVoice,
  PlanTier,
  ProcessingMode,
  SermonJob,
  SubtitleCue,
  UserProfile,
  YouTubeStatus,
  YouTubeUploadPayload,
  YouTubeUploadProgress,
  YouTubeUploadResult,
} from "./types";

export const API_BASE = (
  process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8080"
).replace(/\/$/, "");

async function apiFetch<T>(
  path: string,
  options: RequestInit = {},
  idToken?: string | null
): Promise<T> {
  const headers = new Headers(options.headers || {});
  if (idToken) {
    headers.set("Authorization", `Bearer ${idToken}`);
  }
  if (!(options.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
  });

  if (!res.ok) {
    let msg = `Request failed (${res.status})`;
    try {
      const data = await res.json();
      msg = data.detail || data.message || msg;
    } catch {
      // ignore json parse failure
    }
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}

export async function fetchPlans(): Promise<{
  plans: PlanTier[];
  voices: GeminiVoice[];
  free_trial_credits: number;
}> {
  return apiFetch("/api/plans");
}

export async function fetchPublicDemo(): Promise<{
  demo: SermonJob | null;
  demos?: SermonJob[];
}> {
  return apiFetch("/api/public/demo");
}

export async function fetchMe(
  idToken: string
): Promise<{ user: UserProfile; jobs: SermonJob[] }> {
  return apiFetch("/api/me", {}, idToken);
}

export async function estimateProcessingCost(
  durationSeconds: number,
  enableDubbing: boolean
): Promise<CostEstimate> {
  return apiFetch("/api/estimate", {
    method: "POST",
    body: JSON.stringify({
      duration_seconds: durationSeconds,
      enable_dubbing: enableDubbing,
    }),
  });
}

export async function uploadSermonVideo(
  idToken: string,
  params: {
    file: File;
    title: string;
    processingMode: ProcessingMode;
    enableDubbing: boolean;
    dubVoice: string;
    glossary: string;
  }
): Promise<{ job: SermonJob; credits_remaining: number }> {
  const form = new FormData();
  form.append("file", params.file);
  form.append("title", params.title);
  form.append("processing_mode", params.processingMode);
  form.append("enable_dubbing", String(params.enableDubbing));
  form.append("dub_voice", params.dubVoice);
  form.append("glossary", params.glossary);

  return apiFetch(
    "/api/jobs/upload",
    {
      method: "POST",
      body: form,
    },
    idToken
  );
}

export async function createGoogleDriveJob(
  idToken: string,
  params: {
    driveUrl: string;
    title?: string;
    processingMode: ProcessingMode;
    enableDubbing: boolean;
    dubVoice: string;
    glossary: string[];
  }
): Promise<{ job: SermonJob }> {
  return apiFetch(
    "/api/jobs/google-drive",
    {
      method: "POST",
      body: JSON.stringify({
        drive_url: params.driveUrl,
        title: params.title || undefined,
        processing_mode: params.processingMode,
        enable_dubbing: params.enableDubbing,
        dub_voice: params.dubVoice,
        glossary: params.glossary,
      }),
    },
    idToken
  );
}

export async function fetchJob(
  idToken: string,
  jobId: string
): Promise<{ job: SermonJob }> {
  return apiFetch(`/api/jobs/${jobId}`, {}, idToken);
}

export async function saveJobCues(
  idToken: string,
  jobId: string,
  cues: SubtitleCue[]
): Promise<{ job: SermonJob }> {
  return apiFetch(
    `/api/jobs/${jobId}/cues`,
    {
      method: "PATCH",
      body: JSON.stringify({ cues }),
    },
    idToken
  );
}

export async function retranslateCueApi(
  idToken: string,
  jobId: string,
  cueId: string,
  rwText: string,
  glossary: string[],
  contextPrev: string,
  contextNext: string
): Promise<{ cue_id: string; rw: string; en: string }> {
  return apiFetch(
    `/api/jobs/${jobId}/cues/${cueId}/retranslate`,
    {
      method: "POST",
      body: JSON.stringify({
        rw_text: rwText,
        glossary,
        context_prev: contextPrev,
        context_next: contextNext,
      }),
    },
    idToken
  );
}

export async function regenerateDubApi(
  idToken: string,
  jobId: string,
  voiceName: string
): Promise<{ job: SermonJob }> {
  return apiFetch(
    `/api/jobs/${jobId}/dub`,
    {
      method: "POST",
      body: JSON.stringify({ voice_name: voiceName }),
    },
    idToken
  );
}

export async function deleteJobApi(
  idToken: string,
  jobId: string
): Promise<{ deleted: boolean }> {
  return apiFetch(`/api/jobs/${jobId}`, { method: "DELETE" }, idToken);
}

export async function createCheckoutApi(
  idToken: string,
  planId: string
): Promise<{ checkout_url: string; session_id: string }> {
  return apiFetch(
    "/api/billing/checkout",
    {
      method: "POST",
      body: JSON.stringify({
        plan_id: planId,
        success_url: `${window.location.origin}/?checkout=success&plan=${planId}`,
        cancel_url: `${window.location.origin}/?checkout=canceled`,
      }),
    },
    idToken
  );
}

export async function createBillingPortalApi(
  idToken: string
): Promise<{ portal_url: string }> {
  return apiFetch("/api/billing/portal", { method: "POST" }, idToken);
}

export async function downloadSrtTrack(
  jobId: string,
  lang: "rw" | "en",
  filenameStem: string,
  idToken?: string | null,
  isPublicDemo = false
): Promise<void> {
  const endpoint = isPublicDemo
    ? `${API_BASE}/api/public/demo/export/${lang}?job_id=${encodeURIComponent(jobId)}`
    : `${API_BASE}/api/jobs/${jobId}/export/${lang}`;
  const headers: Record<string, string> = {};
  if (idToken && !isPublicDemo) {
    headers.Authorization = `Bearer ${idToken}`;
  }
  const res = await fetch(endpoint, { headers });
  if (!res.ok) throw new Error(`Export failed (${res.status})`);
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${filenameStem}_${lang}.srt`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export async function downloadExportVideo(
  jobId: string,
  includeDub: boolean,
  filenameStem: string,
  idToken?: string | null,
  isPublicDemo = false
): Promise<void> {
  const endpoint = isPublicDemo
    ? `${API_BASE}/api/public/demo/export-video?job_id=${encodeURIComponent(jobId)}&include_dub=${includeDub}`
    : `${API_BASE}/api/jobs/${jobId}/export-video?include_dub=${includeDub}`;
  const headers: Record<string, string> = {};
  if (idToken && !isPublicDemo) {
    headers.Authorization = `Bearer ${idToken}`;
  }
  const res = await fetch(endpoint, { headers });
  if (!res.ok) {
    let msg = `Video export failed (${res.status})`;
    try {
      const d = await res.json();
      msg = d.detail || msg;
    } catch {
      // ignore
    }
    throw new Error(msg);
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${filenameStem}_${includeDub ? "autodub" : "original"}.mp4`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export async function fetchYouTubeStatus(
  idToken: string
): Promise<YouTubeStatus> {
  return apiFetch("/api/youtube/status", {}, idToken);
}

export async function fetchYouTubeAuthUrl(
  idToken: string,
  returnUrl?: string
): Promise<{ auth_url: string }> {
  const qs = returnUrl ? `?return_url=${encodeURIComponent(returnUrl)}` : "";
  return apiFetch(`/api/youtube/auth-url${qs}`, {}, idToken);
}

export async function disconnectYouTubeApi(
  idToken: string
): Promise<{ disconnected: boolean }> {
  return apiFetch("/api/youtube/disconnect", { method: "POST" }, idToken);
}

export async function uploadJobToYouTubeApi(
  idToken: string,
  jobId: string,
  payload: YouTubeUploadPayload
): Promise<YouTubeUploadResult> {
  return apiFetch(
    `/api/jobs/${jobId}/upload-youtube`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
    idToken
  );
}

export async function uploadJobToYouTubeStreamApi(
  idToken: string,
  jobId: string,
  payload: YouTubeUploadPayload,
  onProgress?: (progress: YouTubeUploadProgress) => void
): Promise<YouTubeUploadResult> {
  const res = await fetch(`${API_BASE}/api/jobs/${jobId}/upload-youtube/stream`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${idToken}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify(payload),
  });

  if (!res.ok) {
    let msg = `YouTube upload failed (${res.status})`;
    try {
      const data = await res.json();
      msg = data.detail || data.message || msg;
    } catch {
      // ignore json parse failure
    }
    throw new Error(msg);
  }

  if (!res.body) {
    throw new Error("Streaming response unavailable from server.");
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let finalResult: YouTubeUploadResult | null = null;

  const processLine = (rawLine: string) => {
    const line = rawLine.trim();
    if (!line) return;
    let evt: Record<string, unknown>;
    try {
      evt = JSON.parse(line) as Record<string, unknown>;
    } catch {
      return;
    }
    if (evt.type === "progress") {
      onProgress?.({
        percent: Number(evt.percent ?? 0),
        stage: String(evt.stage ?? "uploading"),
        message: String(evt.message ?? "Uploading to YouTube..."),
        bytes_uploaded:
          typeof evt.bytes_uploaded === "number" ? evt.bytes_uploaded : undefined,
        total_bytes:
          typeof evt.total_bytes === "number" ? evt.total_bytes : undefined,
      });
    } else if (evt.type === "error") {
      throw new Error(String(evt.detail || "YouTube upload failed."));
    } else if (evt.type === "done" && evt.result) {
      finalResult = evt.result as YouTubeUploadResult;
    }
  };

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split("\n");
    buffer = lines.pop() ?? "";
    for (const line of lines) {
      processLine(line);
    }
  }

  if (buffer.trim()) {
    processLine(buffer);
  }

  if (!finalResult) {
    throw new Error("YouTube upload stream ended unexpectedly before completion.");
  }
  return finalResult;
}
