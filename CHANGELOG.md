# Kids Health Log changes

## 1.1.1 · 18 December 2026

- Sign-ins now last 30 days by default. Existing sessions older than the
  configured limit will need the PIN again. Set `SESSION_DAYS` to 1–400 days.
- HTTPS sessions use Secure cookies. For a trusted HTTPS reverse proxy that
  forwards HTTP to the app, see the [configuration notes](README.md#session-settings).
- The browser receives explicit no-store instructions for app HTML, API data
  and reports. The app restricts scripts to its own origin, blocks framing
  and sends no-referrer and nosniff headers.
- Locking hides records immediately. If the NAS cannot confirm sign-out,
  the app offers a retry. Treat the session as open until it succeeds.
- Added privacy regression tests. The shared PIN and database format stay
  the same. Back up the data folder before upgrading and reload both phones.

## 1.1.0 · 18 December 2026

### Using the log on two phones

- Switching children clears the previous child’s information immediately. Late
  responses can no longer replace the active child’s records.
- Today checks for new entries every 30 seconds while visible with no form open.
  Today, Timeline and Charts show the last sync time, a Refresh button and any
  failed sync.
- The medicine form loads fresh history when opened. If another device changes
  that history before you save, review the new information and save again.
- Editing or deleting a record that another phone has changed now triggers a
  conflict message. The app keeps your draft open so you can copy your notes.

### Medicine entries and reminders

- New amounts start blank. The previous amount appears as a hint. Changing
  medicines clears the old amount, including during edits. Use **Amount unknown**
  if you cannot supply a value.
- A medicine with saved entries keeps its original unit. For a different unit,
  add a new medicine and hide the previous one.
- Reminders use the time being recorded. They check the preceding and following
  entries, the affected rolling 24-hour windows and exclude the entry being
  edited. A time more than one minute ahead of the NAS clock is rejected.
  Smaller positive clock differences are adjusted to the current NAS time.
- Editing a note preserves the original seconds and time zone offset. Repeated
  local times during the autumn clock change have an explicit selector.

### Reports and trackers

- PDF totals show when amounts are missing. Both exports mark unknown amounts.
- Fields with saved values keep their type and cannot be removed individually.
  Old text in a numeric field remains readable in the timeline and exports.
- Download filenames work with names outside the Latin alphabet. The original
  child name stays inside the file. The image includes a font for Devanagari names.

### Updating from 1.0.0

Back up your data, recreate the container with the existing data folder and
reload both phones. See the [update instructions](README.md#everyday-notes).
The database schema and shared PIN are unchanged. Existing records are preserved.
The app cannot reconstruct an original unit or amount that was changed before
this update. Review any affected old entries against your own records.

Custom clients should send the entry revision on edit and delete. For medicine
writes, include the revision returned by the child's medicine-history endpoint
as `history_revision`. Set `amount_unknown` to true when omitting the amount.

## 1.0.0 · 16 December 2026

Initial release with child profiles, configurable trackers, medicine reminders,
charts, CSV and PDF reports, and a Docker image for Synology NAS.
