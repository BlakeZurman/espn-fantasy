// Checks the Eastern-time schedule in worker.mjs. Run: node scheduler/test.mjs
import assert from "node:assert/strict";
import { isRunTime } from "./worker.mjs";

const cases = [
  // Standard time (UTC-5)
  ["2026-11-03T12:00:00Z", true],   // Tue 7:00 AM
  ["2026-11-03T14:00:00Z", true],   // Tue 9:00 AM
  ["2026-11-04T02:00:00Z", true],   // Tue 9:00 PM
  ["2026-11-03T12:15:00Z", false],  // Tue 7:15 AM
  ["2026-11-03T16:15:00Z", false],  // Tue 11:15 AM: Sunday-only slot
  ["2026-11-08T16:15:00Z", true],   // Sun 11:15 AM
  ["2026-11-08T17:45:00Z", true],   // Sun 12:45 PM
  ["2026-11-08T18:15:00Z", false],  // Sun 1:15 PM
  ["2026-11-03T05:00:00Z", false],  // Tue midnight
  // Daylight time (UTC-4)
  ["2026-09-15T11:00:00Z", true],   // 7:00 AM EDT
  ["2026-09-15T12:00:00Z", false],  // 8:00 AM EDT
  ["2026-09-13T15:15:00Z", true],   // Sun 11:15 AM EDT
];

for (const [iso, want] of cases) assert.equal(isRunTime(new Date(iso)), want, iso);
console.log(`scheduler: ${cases.length} schedule checks passed`);
