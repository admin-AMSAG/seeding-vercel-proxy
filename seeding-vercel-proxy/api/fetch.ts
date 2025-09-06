import type { VercelRequest, VercelResponse } from "@vercel/node";

const ALLOWED_HOSTS = new Set([
  "rallynsw.com.au",
  "vicrally.com.au",
  "qldrallychampionship.com",
  "amsag.com.au",
]);

const MAX_BYTES = 25 * 1024 * 1024;
const TIMEOUT_MS = 25_000;
const UA = "Motorsport-Seeding-Ranker/1.0 (+contact: you@example.com)";

function validateUrl(u: string) {
  let url: URL;
  try { url = new URL(u); } catch { throw new Error("Invalid URL"); }
  if (!["http:", "https:"].includes(url.protocol)) throw new Error("Protocol not allowed");
  if (!ALLOWED_HOSTS.has(url.hostname)) throw new Error(`Host not allowed: ${url.hostname}`);
  return url.toString();
}

export default async function handler(req: VercelRequest, res: VercelResponse) {
  try {
    const url = validateUrl(String(req.query.url || ""));
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);

    const upstream = await fetch(url, {
      redirect: "follow",
      headers: { "User-Agent": UA },
      signal: controller.signal,
    }).finally(() => clearTimeout(timer));

    if (!upstream.ok) {
      res.status(upstream.status).json({ error: `Upstream error: ${upstream.status} ${upstream.statusText}` });
      return;
    }

    const lenHdr = upstream.headers.get("content-length");
    if (lenHdr && Number(lenHdr) > MAX_BYTES) {
      res.status(413).json({ error: "Content too large" });
      return;
    }

    res.setHeader("Access-Control-Allow-Origin", "*");
    res.setHeader("Cache-Control", "public, max-age=300");
    res.setHeader("Content-Type", upstream.headers.get("content-type") || "application/octet-stream");

    const reader = upstream.body?.getReader();
    if (!reader) {
      res.status(502).json({ error: "No body from upstream" });
      return;
    }

    let sent = 0;
    res.status(200);
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      sent += value.byteLength;
      if (sent > MAX_BYTES) {
        res.status(413).end("Content too large");
        return;
      }
      res.write(Buffer.from(value));
    }
    res.end();
  } catch (e: any) {
    res.status(400).json({ error: e.message || "Bad request" });
  }
}
