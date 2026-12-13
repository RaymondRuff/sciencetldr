// Five-field cron, evaluated in UTC, for deciding which slots are due.
//
// Small on purpose: the schedule is ours and uses numbers, lists, ranges,
// steps and `*`. Anything else is refused when the schedule is read, so a
// typo fails the tests rather than quietly never firing.

const FIELDS = [
  { name: "minute", low: 0, high: 59 },
  { name: "hour", low: 0, high: 23 },
  { name: "day of month", low: 1, high: 31 },
  { name: "month", low: 1, high: 12 },
  { name: "day of week", low: 0, high: 7 },
];

function expand(text, { name, low, high }) {
  const values = new Set();
  for (const part of text.split(",")) {
    const match = /^(\*|\d+(?:-\d+)?)(?:\/(\d+))?$/.exec(part);
    if (!match) throw new Error(`cron ${name}: cannot read ${JSON.stringify(part)}`);
    const [, range, stepText] = match;
    const step = stepText === undefined ? 1 : Number(stepText);
    let from = low;
    let to = high;
    if (range !== "*") {
      const [a, b] = range.split("-").map(Number);
      from = a;
      to = b === undefined ? (stepText === undefined ? a : high) : b;
    }
    if (step < 1 || from < low || to > high || from > to) {
      throw new Error(`cron ${name}: ${JSON.stringify(part)} is outside ${low}-${high}`);
    }
    for (let v = from; v <= to; v += step) values.add(v);
  }
  return values;
}

export function parseCron(expression) {
  const parts = expression.trim().split(/\s+/);
  if (parts.length !== 5) throw new Error(`not a 5-field cron: ${JSON.stringify(expression)}`);
  const [minutes, hours, days, months, weekdays] = parts.map((p, i) => expand(p, FIELDS[i]));
  if (weekdays.has(7)) weekdays.add(0); // cron allows both for Sunday
  return {
    expression,
    minutes,
    hours,
    days,
    months,
    weekdays,
    // Standard cron: when both day fields are restricted, either may match.
    anyDay: parts[2] === "*",
    anyWeekday: parts[4] === "*",
  };
}

export function matches(cron, date) {
  if (!cron.minutes.has(date.getUTCMinutes())) return false;
  if (!cron.hours.has(date.getUTCHours())) return false;
  if (!cron.months.has(date.getUTCMonth() + 1)) return false;
  const dayOk = cron.days.has(date.getUTCDate());
  const weekdayOk = cron.weekdays.has(date.getUTCDay());
  if (cron.anyDay && cron.anyWeekday) return true;
  if (cron.anyDay) return weekdayOk;
  if (cron.anyWeekday) return dayOk;
  return dayOk || weekdayOk;
}

const MINUTE = 60_000;

// The slots in (now - windowMinutes, now], oldest first, each a Date on a
// whole minute. `now` is truncated to its minute first, so a tick that starts
// a few seconds late still counts the slot it was scheduled for.
export function slotsWithin(cron, now, windowMinutes) {
  const end = Math.floor(now.getTime() / MINUTE) * MINUTE;
  const slots = [];
  for (let t = end - (windowMinutes - 1) * MINUTE; t <= end; t += MINUTE) {
    const date = new Date(t);
    if (matches(cron, date)) slots.push(date);
  }
  return slots;
}

// 2026-12-14T14:11Z: what a dispatched run is titled with, and searched by.
export function slotId(date) {
  return date.toISOString().slice(0, 16) + "Z";
}
