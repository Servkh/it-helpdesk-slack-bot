// Cloudflare host for the helpdesk bot.
//
// The bot (Dockerfile at the repo root) uses Slack Socket Mode: it only makes outbound
// connections and listens on no port, so nothing here proxies traffic to it. This Worker's
// one job is to keep exactly one container running:
//   - ensure() starts the container if it is not running (first deploy, crash, host restart),
//     restarts it when the code or any setting changed (deploy or `wrangler secret put`), and
//     refreshes its inactivity timeout so it is never put to sleep;
//   - a Durable Object alarm runs ensure() every 30 seconds; a Cron Trigger every 2 minutes
//     re-arms the alarm in case it was ever lost.
// Settings reach the container as environment variables from Worker secrets/vars.
import { DurableObject } from "cloudflare:workers";

// Names the bot reads (see helpdesk/config.py). Only these are passed to the container.
const SETTINGS = [
  "SLACK_BOT_TOKEN", "SLACK_APP_TOKEN", "SLACK_USER_TOKEN", "ONCALL_CHANNEL", "AUTO_ANSWER", "ADMIN_USER_IDS",
  "ANTHROPIC_API_KEY", "CLAUDE_MODEL", "CLAUDE_EFFORT",
  "ATLASSIAN_EMAIL", "ATLASSIAN_API_TOKEN", "CONFLUENCE_BASE_URL", "CONFLUENCE_SPACE_KEY",
  "JIRA_BASE_URL", "JIRA_PROJECT_KEY", "JIRA_ISSUE_TYPE",
  "ORG_NAME", "PASSWORD_RESET_URL", "MFA_SETUP_URL", "IT_PORTAL_URL", "SERVICE_DESK_PHONE",
];
const SIX_HOURS_MS = 6 * 60 * 60 * 1000; // the longest inactivity timeout allowed
const CHECK_EVERY_MS = 30_000;

interface Env {
  BOT: DurableObjectNamespace<HelpdeskBot>;
  CF_VERSION_METADATA: { id: string };
  [name: string]: unknown;
}

export class HelpdeskBot extends DurableObject<Env> {
  /** Settings the container gets, from Worker secrets and vars. */
  private settings(): Record<string, string> {
    const env: Record<string, string> = {};
    for (const name of SETTINGS) {
      const value = this.env[name];
      if (typeof value === "string" && value !== "") env[name] = value;
    }
    return env;
  }

  /** Changes when the code (Worker version) or any setting changes. Only this hash is stored. */
  private async fingerprint(env: Record<string, string>): Promise<string> {
    const version = this.env.CF_VERSION_METADATA?.id ?? "unknown";
    const bytes = new TextEncoder().encode(version + "\n" + JSON.stringify(env));
    const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
    return version + ":" + Array.from(digest.slice(0, 8), (b) => b.toString(16).padStart(2, "0")).join("");
  }

  /** Start (or restart) the container if needed; returns what happened, for logs. */
  async ensure(): Promise<string> {
    const container = (this.ctx as any).container;
    if (!container) return "no container binding";
    const env = this.settings();
    const current = await this.fingerprint(env);
    const startedWith = await this.ctx.storage.get<string>("fingerprint");
    let action = "already running";

    if (container.running && startedWith !== current) {
      // New deploy or changed secret: replace the container so it runs the new code and settings.
      await container.destroy();
      action = `restarted for ${current.split(":")[0]} (code or settings changed)`;
    }
    if (!container.running) {
      if (!env.SLACK_BOT_TOKEN || !env.SLACK_APP_TOKEN) return "not started: Slack secrets missing";
      container.start({ image: container.images?.base, instance: "lite", enableInternet: true, env });
      await this.ctx.storage.put("fingerprint", current);
      if (action === "already running") action = "started";
      // Log the exit so a stop shows up in Workers logs; the next check restarts it.
      container.monitor().then(
        () => console.log("container exited"),
        (err: unknown) => console.error("container stopped with error", err),
      );
    }
    await container.setInactivityTimeout(SIX_HOURS_MS);
    if ((await this.ctx.storage.getAlarm()) === null) await this.ctx.storage.setAlarm(Date.now() + CHECK_EVERY_MS);
    return action;
  }

  async alarm(): Promise<void> {
    try {
      const result = await this.ensure();
      if (result !== "already running") console.log(`helpdesk bot (alarm): ${result}`);
    } finally {
      await this.ctx.storage.setAlarm(Date.now() + CHECK_EVERY_MS);
    }
  }

  /** Health check: running state and versions only, never settings. */
  async status(): Promise<{ running: boolean; version: string; current: boolean }> {
    const started = (await this.ctx.storage.get<string>("fingerprint")) ?? "";
    return {
      running: Boolean((this.ctx as any).container?.running),
      version: started.split(":")[0] || "none",
      current: started === (await this.fingerprint(this.settings())),
    };
  }
}

function bot(env: Env) {
  return env.BOT.get(env.BOT.idFromName("singleton"));
}

export default {
  async scheduled(_event: ScheduledController, env: Env): Promise<void> {
    const result = await bot(env).ensure();
    if (result !== "already running") console.log(`helpdesk bot: ${result}`);
  },

  // Health check only: reveals no settings.
  async fetch(request: Request, env: Env): Promise<Response> {
    if (new URL(request.url).pathname !== "/status") return new Response("Not found", { status: 404 });
    return Response.json(await bot(env).status());
  },
};
