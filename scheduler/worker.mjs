// Starts the "Fantasy reports" GitHub workflow on time. GitHub's own schedule skips or delays runs
// by hours, which left the site showing last week's lineup. Cloudflare fires this every 15 minutes
// (UTC); it checks the Eastern time, so the schedule follows daylight saving on its own.

const REPO = "BlakeZurman/espn-fantasy";
const WORKFLOW = "reports.yml";

// Every 15 minutes from start to end, inclusive: ["11:00", "11:15", ...].
function every15(start, end) {
  const toMin = (s) => +s.slice(0, 2) * 60 + +s.slice(3);
  const out = [];
  for (let m = toMin(start); m <= toMin(end); m += 15) {
    out.push(`${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`);
  }
  return out;
}

// Eastern times, "HH:MM", multiples of 15 minutes (the Worker fires every 15).
// Daily: every hour from 7 AM (right after ESPN processes waivers) to 11 PM.
export const DAILY = every15("07:00", "23:00").filter((t) => t.endsWith(":00"));
// Game days: every 15 minutes in the run-up to kickoff, to catch inactives and late news.
export const GAME_DAYS = {
  Sun: every15("11:00", "13:00"),  // 1 PM games (inactives come out ~11:30)
  Mon: every15("19:00", "20:15"),  // Monday night, 8:15 PM kickoff
  Thu: every15("19:00", "20:15"),  // Thursday night, 8:15 PM kickoff
};

export function isRunTime(date) {
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat("en-US", {
      timeZone: "America/New_York", weekday: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
    }).formatToParts(date).map((p) => [p.type, p.value]));
  const hhmm = `${parts.hour}:${parts.minute}`;
  return DAILY.includes(hhmm) || (GAME_DAYS[parts.weekday] || []).includes(hhmm);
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
