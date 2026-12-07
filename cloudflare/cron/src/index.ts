/* Render's free web service sleeps when idle, so this request may first wait
 * about a minute for it to wake up. */
export default {
  async scheduled(_controller, env) {
    const res = await fetch(new URL("/api/internal/due-date-reminders/", env.API_URL), {
      method: "POST",
      headers: { "x-cron-secret": env.CRON_SECRET, "x-proxy-secret": env.PROXY_SECRET },
    });
    if (!res.ok) throw new Error(`Due-date reminders failed: HTTP ${res.status}`);
    console.log("Due-date reminders", await res.text());
  },
} satisfies ExportedHandler<Env>;
