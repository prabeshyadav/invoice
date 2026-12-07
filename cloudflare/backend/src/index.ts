import { Container, getContainer } from "@cloudflare/containers";

/* Django runs gunicorn on 8000 (Dockerfile CMD). Postgres and SMTP are on the
 * internet, so outbound access is on. The container sleeps when idle; the next
 * request starts it again (a few seconds, migrations included). */
export class Backend extends Container<Env> {
  defaultPort = 8000;
  sleepAfter = "15m";
  enableInternet = true;

  constructor(ctx: DurableObjectState<{}>, env: Env) {
    super(ctx, env);
    this.envVars = Object.fromEntries(
      Object.entries(env).filter((entry): entry is [string, string] => typeof entry[1] === "string")
    );
  }
}

export default {
  fetch(request, env) {
    return getContainer(env.BACKEND).fetch(request);
  },

  async scheduled(_controller, env) {
    const res = await getContainer(env.BACKEND).fetch(
      new Request("http://backend/api/internal/due-date-reminders/", {
        method: "POST",
        headers: { "x-cron-secret": env.CRON_SECRET },
      })
    );
    if (!res.ok) throw new Error(`Due-date reminders failed: HTTP ${res.status}`);
    console.log("Due-date reminders", await res.text());
  },
} satisfies ExportedHandler<Env>;
