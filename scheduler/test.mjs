// Checks the Eastern-time schedule in worker.mjs. Run: node scheduler/test.mjs
import assert from "node:assert/strict";
import { DAILY, GAME_DAYS, isRunTime } from "./worker.mjs";

assert.equal(DAILY.length, 17);  // 7 AM-11 PM hourly
assert.deepEqual(GAME_DAYS.Mon, ["19:00", "19:15", "19:30", "19:45", "20:00", "20:15"]);
assert.equal(GAME_DAYS.Sun.length, 9);  // 11:00-1:00 every 15 min

const cases = [
  // Standard time (UTC-5). 2026-11-03 is a Tuesday.
  ["2026-11-03T12:00:00Z", true],   // Tue 7:00 AM
  ["2026-11-03T15:00:00Z", true],   // Tue 10:00 AM (new hourly slot)
  ["2026-11-04T04:00:00Z", true],   // Tue 11:00 PM
  ["2026-11-04T05:00:00Z", false],  // Tue midnight
  ["2026-11-03T11:00:00Z", false],  // Tue 6:00 AM
  ["2026-11-03T12:15:00Z", false],  // Tue 7:15 AM
  ["2026-11-04T00:15:00Z", false],  // Tue 7:15 PM: only Mon/Thu have evening extras
  ["2026-11-08T16:15:00Z", true],   // Sun 11:15 AM
  ["2026-11-08T17:45:00Z", true],   // Sun 12:45 PM
  ["2026-11-08T18:00:00Z", true],   // Sun 1:00 PM
  ["2026-11-08T18:15:00Z", false],  // Sun 1:15 PM
  ["2026-11-06T00:30:00Z", true],   // Thu 7:30 PM
  ["2026-11-06T01:15:00Z", true],   // Thu 8:15 PM kickoff
  ["2026-11-06T01:30:00Z", false],  // Thu 8:30 PM
  ["2026-11-10T00:45:00Z", true],   // Mon 7:45 PM
  // Daylight time (UTC-4)
  ["2026-09-15T11:00:00Z", true],   // Tue 7:00 AM EDT
  ["2026-09-15T12:00:00Z", true],   // Tue 8:00 AM EDT (new hourly slot)
  ["2026-09-15T10:00:00Z", false],  // Tue 6:00 AM EDT
  ["2026-09-13T15:15:00Z", true],   // Sun 11:15 AM EDT
];

for (const [iso, want] of cases) assert.equal(isRunTime(new Date(iso)), want, iso);
console.log(`scheduler: ${cases.length} schedule checks passed`);
