'use strict';

// History is newest first. Exclude the entry being edited, even when it moves in time.
function medicineContext(events, medicineId, editingId, at) {
  const day = 86400000;
  const rows = events.filter((e) => e.medicine === medicineId && e.id !== editingId);
  const previous = rows.find((e) => Date.parse(e.ts) <= at);
  const next = rows.findLast((e) => Date.parse(e.ts) > at);

  // The added dose can affect both its own rolling window and windows ending at later doses.
  // Count existing doses only, using the half-open interval (end - 24h, end].
  const times = rows.map((e) => Date.parse(e.ts))
    .filter((t) => t > at - day && t < at + day).reverse();
  let start = 0, peak = 0;
  times.forEach((end, i) => {
    while (times[start] <= Math.max(at, end) - day) start++;
    peak = Math.max(peak, i + 1 - start);
  });
  return { previous, next, peak };
}

if (typeof module !== 'undefined') module.exports = { medicineContext };
