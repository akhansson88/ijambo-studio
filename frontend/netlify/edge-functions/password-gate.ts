import type { Context } from "https://edge.netlify.com";

const COOKIE_NAME = "ijambo_site_access";

async function signToken(password: string, secret: string): Promise<string> {
  const enc = new TextEncoder();
  const key = await crypto.subtle.importKey(
    "raw",
    enc.encode(secret),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"]
  );
  const sig = await crypto.subtle.sign("HMAC", key, enc.encode(`ok:${password}`));
  return Array.from(new Uint8Array(sig))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

function getCookie(cookieHeader: string | null, name: string): string | null {
  if (!cookieHeader) return null;
  for (const part of cookieHeader.split(";")) {
    const [k, ...v] = part.trim().split("=");
    if (k === name) return decodeURIComponent(v.join("="));
  }
  return null;
}

function renderGatePage(errorMessage = ""): Response {
  const html = `<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Ijambo Studio — Private Preview Access</title>
  <style>
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
      min-height: 100vh;
      display: flex;
      align-items: center;
      justify-content: center;
      background: radial-gradient(circle at top, #162240 0%, #0B1120 55%, #060913 100%);
      color: #F8FAFC;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      padding: 24px;
    }
    .card {
      width: 100%;
      max-width: 420px;
      background: rgba(17, 26, 46, 0.88);
      border: 1px solid rgba(245, 158, 11, 0.28);
      border-radius: 20px;
      padding: 36px 32px;
      box-shadow: 0 24px 64px rgba(0, 0, 0, 0.55);
      backdrop-filter: blur(12px);
    }
    .badge {
      display: inline-flex;
      align-items: center;
      gap: 8px;
      padding: 6px 12px;
      border-radius: 999px;
      background: rgba(245, 158, 11, 0.14);
      border: 1px solid rgba(245, 158, 11, 0.35);
      color: #FBBF24;
      font-size: 12px;
      font-weight: 600;
      letter-spacing: 0.04em;
      text-transform: uppercase;
      margin-bottom: 18px;
    }
    h1 {
      font-size: 26px;
      font-weight: 700;
      letter-spacing: -0.02em;
      margin-bottom: 6px;
    }
    .motto {
      color: #94A3B8;
      font-size: 14px;
      margin-bottom: 24px;
      line-height: 1.5;
    }
    label {
      display: block;
      font-size: 13px;
      font-weight: 600;
      color: #CBD5E1;
      margin-bottom: 8px;
    }
    input[type="password"] {
      width: 100%;
      padding: 12px 14px;
      border-radius: 12px;
      border: 1px solid rgba(148, 163, 184, 0.25);
      background: #060913;
      color: #F8FAFC;
      font-size: 15px;
      outline: none;
      margin-bottom: 16px;
    }
    input[type="password"]:focus {
      border-color: #F59E0B;
      box-shadow: 0 0 0 3px rgba(245, 158, 11, 0.2);
    }
    button {
      width: 100%;
      padding: 13px 16px;
      border: none;
      border-radius: 12px;
      background: linear-gradient(135deg, #F59E0B 0%, #D97706 100%);
      color: #060913;
      font-size: 15px;
      font-weight: 700;
      cursor: pointer;
      transition: transform 0.15s ease, filter 0.15s ease;
    }
    button:hover { filter: brightness(1.08); transform: translateY(-1px); }
    .err {
      margin-bottom: 14px;
      padding: 10px 12px;
      border-radius: 10px;
      background: rgba(239, 68, 68, 0.14);
      border: 1px solid rgba(239, 68, 68, 0.4);
      color: #FCA5A5;
      font-size: 13px;
    }
  </style>
</head>
<body>
  <div class="card">
    <div class="badge">Protected Preview</div>
    <h1>Ijambo Studio</h1>
    <p class="motto">Reach out with the word to new audiences.<br />Enter the site access password to continue.</p>
    ${errorMessage ? `<div class="err">${errorMessage}</div>` : ""}
    <form method="POST" action="/__unlock">
      <label for="pw">Access Password</label>
      <input id="pw" name="password" type="password" placeholder="Enter password" required autofocus />
      <button type="submit">Unlock Ijambo Studio</button>
    </form>
  </div>
</body>
</html>`;
  return new Response(html, {
    status: 401,
    headers: {
      "content-type": "text/html; charset=utf-8",
      "cache-control": "no-store",
    },
  });
}

export default async function handler(request: Request, context: Context) {
  const sitePassword = Netlify.env.get("SITE_PASSWORD") || "";
  if (!sitePassword) {
    return context.next();
  }
  const signingSecret = Netlify.env.get("SITE_PASSWORD_SECRET") || sitePassword + "_hmac_v1";
  const expectedToken = await signToken(sitePassword, signingSecret);

  const url = new URL(request.url);

  if (url.pathname === "/__unlock" && request.method === "POST") {
    const formData = await request.formData();
    const submitted = String(formData.get("password") || "").trim();
    if (submitted === sitePassword) {
      return new Response(null, {
        status: 303,
        headers: {
          location: "/",
          "set-cookie": `${COOKIE_NAME}=${encodeURIComponent(expectedToken)}; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=2592000`,
          "cache-control": "no-store",
        },
      });
    }
    return renderGatePage("Incorrect password. Please try again.");
  }

  // Also support HTTP Basic Auth header for automated tests/tools
  const authHeader = request.headers.get("authorization");
  if (authHeader && authHeader.startsWith("Basic ")) {
    try {
      const decoded = atob(authHeader.slice(6));
      const pwd = decoded.includes(":") ? decoded.split(":").slice(1).join(":") : decoded;
      if (pwd === sitePassword) {
        return context.next();
      }
    } catch {
      // fall through to cookie check
    }
  }

  const cookieVal = getCookie(request.headers.get("cookie"), COOKIE_NAME);
  if (cookieVal === expectedToken) {
    return context.next();
  }

  return renderGatePage();
}
