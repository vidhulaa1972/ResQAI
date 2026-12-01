/**
 * Netlify Edge Function: Reverse proxy for /api/* -> Flask backend.
 *
 * Reads RESQAI_BACKEND_URL and optional RESQAI_PROXY_SECRET from Netlify
 * environment variables (never hardcoded in frontend files).
 * Works across Production, Branch Deploys, and Netlify Deploy Preview URLs.
 */

const HOP_BY_HOP_HEADERS = new Set([
  "connection",
  "keep-alive",
  "proxy-authenticate",
  "proxy-authorization",
  "te",
  "trailer",
  "transfer-encoding",
  "upgrade",
  "host",
]);

function readEnv(key) {
  if (typeof Netlify !== "undefined" && Netlify.env && typeof Netlify.env.get === "function") {
    return Netlify.env.get(key) || "";
  }
  if (typeof Deno !== "undefined" && Deno.env && typeof Deno.env.get === "function") {
    return Deno.env.get(key) || "";
  }
  return "";
}

export default async function handler(request) {
  const backendBase = readEnv("RESQAI_BACKEND_URL").trim().replace(/\/+$/, "");
  if (!backendBase) {
    return new Response(
      JSON.stringify({
        error: "RESQAI_BACKEND_URL is not configured in Netlify environment variables.",
        code: "PROXY_NOT_CONFIGURED",
      }),
      {
        status: 503,
        headers: {
          "Content-Type": "application/json",
          "Cache-Control": "no-store",
        },
      }
    );
  }

  const incomingUrl = new URL(request.url);
  const targetUrl = `${backendBase}${incomingUrl.pathname}${incomingUrl.search}`;

  const forwardHeaders = new Headers();
  for (const [key, value] of request.headers.entries()) {
    if (!HOP_BY_HOP_HEADERS.has(key.toLowerCase())) {
      forwardHeaders.set(key, value);
    }
  }
  forwardHeaders.set("X-Forwarded-Host", incomingUrl.host);
  forwardHeaders.set("X-Forwarded-Proto", incomingUrl.protocol.replace(":", ""));

  const proxySecret = readEnv("RESQAI_PROXY_SECRET").trim();
  const proxyHeader = readEnv("RESQAI_PROXY_SECRET_HEADER").trim() || "X-ResQAI-Proxy-Secret";
  if (proxySecret) {
    forwardHeaders.set(proxyHeader, proxySecret);
  }

  const method = request.method.toUpperCase();
  const hasBody = method !== "GET" && method !== "HEAD";
  const fetchInit = {
    method,
    headers: forwardHeaders,
    redirect: "manual",
  };
  if (hasBody && request.body) {
    fetchInit.body = request.body;
    fetchInit.duplex = "half";
  }

  try {
    const upstream = await fetch(targetUrl, fetchInit);
    const responseHeaders = new Headers();
    for (const [key, value] of upstream.headers.entries()) {
      if (!HOP_BY_HOP_HEADERS.has(key.toLowerCase())) {
        responseHeaders.set(key, value);
      }
    }
    return new Response(upstream.body, {
      status: upstream.status,
      statusText: upstream.statusText,
      headers: responseHeaders,
    });
  } catch (err) {
    return new Response(
      JSON.stringify({
        error: `Unable to reach ResQAI Flask backend: ${err?.message || "network error"}`,
        code: "BACKEND_UNREACHABLE",
      }),
      {
        status: 502,
        headers: {
          "Content-Type": "application/json",
          "Cache-Control": "no-store",
        },
      }
    );
  }
}
