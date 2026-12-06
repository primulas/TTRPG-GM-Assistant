/**
 * Cloudflare Worker: TTRPG GM Assistant Bug Report Proxy to GitHub Issues
 *
 * This worker acts as a secure intermediary between the local desktop app
 * and GitHub. It receives bug reports from users and creates GitHub Issues
 * using a secret GitHub Personal Access Token stored in Cloudflare.
 *
 * ==============================================================================
 * CLOUDFLARE DEPLOYMENT INSTRUCTIONS (2-3 MINUTES):
 * ==============================================================================
 * 1. Log in to your Cloudflare Dashboard (dash.cloudflare.com).
 * 2. In the left navigation, go to "Compute (Workers & Pages)" -> "Create application".
 * 3. Click "Create Worker", name it (e.g. `gm-assistant-bug-proxy`), and click "Deploy".
 * 4. Click "Edit code", paste the entire contents of this file, and click "Deploy".
 * 5. Go to the Worker's "Settings" tab -> "Variables and Secrets".
 * 6. Add two Secrets (click "Add", enter name, check "Encrypt", paste value):
 *      - GITHUB_TOKEN : Your GitHub Fine-Grained Personal Access Token (PAT)
 *                       (Generate at: github.com/settings/tokens?type=beta)
 *                       Permissions: Repository -> Issues: Read and Write.
 *      - GITHUB_REPO  : Your GitHub repo path, e.g. "your-username/TTRPG-GM-Assistant"
 * 7. Copy your Worker URL (e.g. `https://gm-assistant-bug-proxy.yourname.workers.dev`).
 * 8. In your app's `backend/.env`, set:
 *      BUG_REPORT_PROXY_URL=https://gm-assistant-bug-proxy.yourname.workers.dev
 * ==============================================================================
 */

const MAX_BODY_BYTES = 32768;
const MAX_REPORTS_PER_HOUR = 3;

async function checkIpRateLimit(request, env) {
  const clientIp = (request.headers.get("CF-Connecting-IP") || "unknown").trim();
  const limit = Number(env.RATE_LIMIT_PER_HOUR || MAX_REPORTS_PER_HOUR);
  const hourBucket = Math.floor(Date.now() / 3600000);
  const cacheUrl = new URL(`https://rate-limit.invalid/${encodeURIComponent(clientIp)}/${hourBucket}`);
  const cache = caches.default;
  const cached = await cache.match(cacheUrl);
  const currentCount = cached ? Number(await cached.text()) || 0 : 0;
  if (currentCount >= limit) {
    return false;
  }
  await cache.put(
    cacheUrl,
    new Response(String(currentCount + 1), {
      headers: { "Cache-Control": "public, max-age=3600" },
    })
  );
  return true;
}

export default {
  async fetch(request, env, ctx) {
    // 1. Handle CORS Preflight for browser fetch calls
    if (request.method === "OPTIONS") {
      return new Response(null, {
        status: 204,
        headers: {
          "Access-Control-Allow-Origin": "*",
          "Access-Control-Allow-Methods": "POST, OPTIONS",
          "Access-Control-Allow-Headers": "Content-Type",
          "Access-Control-Max-Age": "86400",
        },
      });
    }

    if (request.method !== "POST") {
      return new Response(JSON.stringify({ error: "Method not allowed. Use POST." }), {
        status: 405,
        headers: { "Content-Type": "application/json", "Access-Control-Allow-Origin": "*" },
      });
    }

    // Verify Worker configuration
    if (!env.GITHUB_TOKEN || !env.GITHUB_REPO) {
      return new Response(
        JSON.stringify({
          error: "Cloudflare Worker configuration incomplete: GITHUB_TOKEN or GITHUB_REPO secret missing in dashboard.",
        }),
        {
          status: 500,
          headers: { "Content-Type": "application/json", "Access-Control-Allow-Origin": "*" },
        }
      );
    }

    const contentLengthHeader = Number(request.headers.get("Content-Length") || "0");
    if (contentLengthHeader > MAX_BODY_BYTES) {
      return new Response(JSON.stringify({ error: "Payload too large (max 32 KB)." }), {
        status: 413,
        headers: { "Content-Type": "application/json", "Access-Control-Allow-Origin": "*" },
      });
    }

    const allowed = await checkIpRateLimit(request, env);
    if (!allowed) {
      return new Response(
        JSON.stringify({ error: "Rate limit exceeded (max 3 reports per hour). Please try again later." }),
        {
          status: 429,
          headers: { "Content-Type": "application/json", "Access-Control-Allow-Origin": "*" },
        }
      );
    }

    try {
      const rawText = await request.text();
      if (new TextEncoder().encode(rawText).length > MAX_BODY_BYTES) {
        return new Response(JSON.stringify({ error: "Payload too large (max 32 KB)." }), {
          status: 413,
          headers: { "Content-Type": "application/json", "Access-Control-Allow-Origin": "*" },
        });
      }
      const payload = JSON.parse(rawText);

      const titleRaw = (payload.title || "User Reported Issue").trim();
      const title = titleRaw.slice(0, 140);
      const description = (payload.description || "No description provided.").trim().slice(0, 4000);
      const reporter = (payload.reporter || "Anonymous User").trim().slice(0, 80);
      const system = payload.system || {};
      const campaignName = payload.include_campaign_name === true
        ? String(payload.campaign_name || "None").slice(0, 80)
        : "Redacted (local campaign)";
      const ruleset = String(payload.active_ruleset || "Custom").slice(0, 60);
      const logs = Array.isArray(payload.logs)
        ? payload.logs.slice(-40).map((l) => String(l).slice(0, 240)).join("\n")
        : "";

      // Format markdown issue body
      const issueBody = [
        `### 🐞 Bug Description`,
        description,
        "",
        `### 👤 Reporter`,
        `**Reported by:** ${reporter}`,
        "",
        `### 💻 System & Environment`,
        `- **OS / Platform:** ${system.os_release || system.platform || "Unknown"}`,
        `- **Python Version:** ${system.python_version || "Unknown"}`,
        `- **CPU Cores:** ${system.cpu_count || "Unknown"}`,
        `- **Hardware Mode:** ${system.hardware_mode || "Unknown"}`,
        `- **Keychain Backend:** ${system.keychain_backend || "Unknown"}`,
        `- **Active Campaign:** ${campaignName} (${ruleset})`,
        "",
        `<details>`,
        `<summary>📋 Recent Application Logs (${Array.isArray(payload.logs) ? Math.min(payload.logs.length, 40) : 0} events)</summary>`,
        "",
        "```text",
        logs || "No logs captured.",
        "```",
        "</details>",
        "",
        `*Created via TTRPG GM Assistant In-App Reporter at ${new Date().toUTCString()}*`
      ].join("\n");

      // 2. Call GitHub REST API to create Issue
      const ghRes = await fetch(`https://api.github.com/repos/${env.GITHUB_REPO}/issues`, {
        method: "POST",
        headers: {
          "Authorization": `Bearer ${env.GITHUB_TOKEN}`,
          "User-Agent": "TTRPG-GM-Assistant-Bug-Reporter",
          "Content-Type": "application/json",
          "Accept": "application/vnd.github+json",
        },
        body: JSON.stringify({
          title: `[Bug]: ${title}`,
          body: issueBody,
          labels: ["bug", "user-report"],
        }),
      });

      if (!ghRes.ok) {
        const ghErr = await ghRes.text();
        return new Response(
          JSON.stringify({ error: `GitHub API error (${ghRes.status}): ${ghErr}` }),
          { status: ghRes.status, headers: { "Content-Type": "application/json", "Access-Control-Allow-Origin": "*" } }
        );
      }

      const issueData = await ghRes.json();
      return new Response(
        JSON.stringify({
          success: true,
          issue_number: issueData.number,
          issue_url: issueData.html_url,
          message: `Issue #${issueData.number} successfully opened on GitHub!`
        }),
        {
          status: 201,
          headers: { "Content-Type": "application/json", "Access-Control-Allow-Origin": "*" },
        }
      );
    } catch (err) {
      return new Response(
        JSON.stringify({ error: `Failed to process bug report: ${err.message}` }),
        { status: 500, headers: { "Content-Type": "application/json", "Access-Control-Allow-Origin": "*" } }
      );
    }
  },
};
