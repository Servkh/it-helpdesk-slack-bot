// Cloudflare host for the helpdesk bot.
//
// The bot (Dockerfile at the repo root) uses Slack Socket Mode: it only makes outbound
// connections and listens on no port, so nothing here proxies traffic to it. This Worker's
// one job is to keep exactly one container running:
//   - ensure() starts the container if it is not running (first deploy, crash, host restart),
//     restarts it when a new Worker version was deployed (so code changes go live), and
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
  /** Start (or restart) the container if needed; returns what happened, for logs. */
  async ensure(): Promise<string> {
    const container = (this.ctx as any).container;
    if (!container) return "no container binding";
    const version = this.env.CF_VERSION_METADATA?.id ?? "unknown";
    const startedWith = await this.ctx.storage.get<string>("version");
    let action = "already running";

    if (container.running && startedWith !== version) {
      // New deploy: stop the container built from the old image so the new one takes over.
      await container.destroy();
      action = `restarted for version ${version}`;
    }
    if (!container.running) {
      const env: Record<string, string> = {};
      for (const name of SETTINGS) {
        const value = this.env[name];
        if (typeof value === "string" && value !== "") env[name] = value;
      }
      if (!env.SLACK_BOT_TOKEN || !env.SLACK_APP_TOKEN) return "not started: Slack secrets missing";
      container.start({ image: container.images?.base, instance: "lite", enableInternet: true, env });
      await this.ctx.storage.put("version", version);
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

  async status(): Promise<boolean> {
    return Boolean((this.ctx as any).container?.running);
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
    const running = await bot(env).status();
    return Response.json({ running });
  },
};
