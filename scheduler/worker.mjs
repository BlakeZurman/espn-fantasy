// Starts the "Fantasy reports" GitHub workflow on time. GitHub's own schedule skips or delays runs
// by hours, which left the site showing last week's lineup. Cloudflare fires this every 15 minutes
// (UTC); it checks the Eastern time, so the schedule follows daylight saving on its own.

const REPO = "BlakeZurman/espn-fantasy";
const WORKFLOW = "reports.yml";

// Eastern times, "HH:MM". Daily: 7 AM right after ESPN processes waivers, then every 3 hours.
const DAILY = ["07:00", "09:00", "12:00", "15:00", "18:00", "21:00"];
// Sunday extras: catch inactives before the 1 PM games.
const SUNDAY = ["11:15", "11:45", "12:15", "12:45"];

export function isRunTime(date) {
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat("en-US", {
      timeZone: "America/New_York", weekday: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
    }).formatToParts(date).map((p) => [p.type, p.value]));
  const hhmm = `${parts.hour}:${parts.minute}`;
  return DAILY.includes(hhmm) || (parts.weekday === "Sun" && SUNDAY.includes(hhmm));
}

async function dispatch(token) {
  const res = await fetch(`https://api.github.com/repos/${REPO}/actions/workflows/${WORKFLOW}/dispatches`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
      Accept: "application/vnd.github+json",
      "User-Agent": "espn-fantasy-scheduler",
    },
    body: JSON.stringify({ ref: "main", inputs: { email: "none" } }),
  });
  // 204 = started. After the season the workflow disables itself and GitHub answers 403/422 here.
  if (res.status !== 204) throw new Error(`GitHub ${res.status}: ${await res.text()}`);
}

export default {
  async scheduled(event, env) {
    // Round to the minute: Cloudflare can fire a few seconds after the slot.
    const slot = new Date(Math.floor(event.scheduledTime / 60000) * 60000);
    if (isRunTime(slot)) await dispatch(env.GITHUB_TOKEN);
  },
};
