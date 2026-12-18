"""Kids Health Log: a small self-hosted tracker for sick days."""
import csv
import hashlib
import io
import json
import math
import os
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import auth, db, fmt

APP_VERSION = "1.1.1"
STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")

app = FastAPI(title="Kids Health Log", docs_url=None, redoc_url=None, openapi_url=None)

@app.middleware("http")
async def privacy_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    if request.url.path == "/" or request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    if response.headers.get("content-type", "").startswith("text/html"):
        # The current UI uses style attributes for colours and chart dimensions.
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; object-src 'none'; base-uri 'none'; "
            "frame-ancestors 'none'; form-action 'self'"
        )
        response.headers["X-Frame-Options"] = "DENY"
    return response


# Validated categorical order: the first two (usual case) are blue + orange, distinct for colour-blind eyes too.
KID_COLORS = ["#257DE0", "#F47230", "#00B894", "#F2A600", "#EE7FAC", "#008A17", "#6A4CE2", "#EC4647"]
CUSTOM_FIELD_TYPES = {"number", "choice", "bool", "text"}
MED_UNITS = ["ml", "mg", "drops", "tablet(s)", "suppository", "sachet(s)", "puff(s)", "spray(s)"]


# --------------------------------------------------------------------------- helpers

def bad(msg: str, code: int = 400):
    raise HTTPException(status_code=code, detail=msg)


def get_conn():
    conn = db.connect()
    try:
        yield conn
    finally:
        conn.close()


def require_auth(request: Request, conn=Depends(get_conn)):
    if not auth.token_valid(conn, request.cookies.get(auth.COOKIE_NAME)):
        bad("Not logged in", 401)
    return conn


def clean_str(value, label, maxlen=60, required=True):
    if value is None:
        value = ""
    if not isinstance(value, str):
        bad(f"{label} must be text")
    value = value.strip()
    if required and not value:
        bad(f"{label} is required")
    if len(value) > maxlen:
        bad(f"{label} is too long (max {maxlen} characters)")
    return value


def parse_num(value, label, allow_none=True):
    if value is None or (isinstance(value, str) and value.strip() == ""):
        if allow_none:
            return None
        bad(f"{label} is required")
    if isinstance(value, bool):
        bad(f"{label} must be a number")
    if isinstance(value, str):
        value = value.strip().replace(",", ".")
    try:
        num = float(value)
    except (TypeError, ValueError):
        bad(f"{label} must be a number")
    if not math.isfinite(num):
        bad(f"{label} must be a number")
    return num


def parse_ts(value) -> str:
    if not isinstance(value, str) or not value:
        bad("Time is required")
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        bad("Time is not valid")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=fmt.TZ)
    dt = dt.astimezone(timezone.utc)
    if dt.year < 2000:
        bad("Time is not valid")
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def entry_time(value):
    # A range end may be in the future. A recorded event may not.
    ts = parse_ts(value)
    now = datetime.now(timezone.utc)
    if fmt.parse_utc(ts) > now + timedelta(seconds=60):
        bad("Choose a time in the past. Check your phone and NAS clocks.")
    return min(ts, now.strftime("%Y-%m-%dT%H:%M:%SZ"))


def revision():
    # Keep using the existing column, with sub-second precision for rapid edits.
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


async def body(request: Request) -> dict:
    try:
        data = await request.json()
    except Exception:
        bad("Invalid request")
    if not isinstance(data, dict):
        bad("Invalid request")
    return data


def load_kid(conn, kid_id):
    row = conn.execute("SELECT * FROM kids WHERE id = ?", (kid_id,)).fetchone()
    if not row:
        bad("Child not found", 404)
    return db.kid_row(row)


def load_tracker(conn, tracker_id):
    row = conn.execute("SELECT * FROM trackers WHERE id = ?", (tracker_id,)).fetchone()
    if not row:
        bad("Tracker not found", 404)
    return db.tracker_row(row)


def all_trackers(conn):
    return [db.tracker_row(r) for r in conn.execute("SELECT * FROM trackers ORDER BY sort_order, id")]


def all_medicines(conn):
    return [db.medicine_row(r) for r in conn.execute("SELECT * FROM medicines ORDER BY name COLLATE NOCASE")]


# --------------------------------------------------------------------------- validation

def validate_fields(raw, existing=None):
    """Validate a tracker's field list. Locked (built-in) fields are kept unchanged."""
    if not isinstance(raw, list):
        bad("Fields must be a list")
    existing = existing or []
    locked = {f["id"]: f for f in existing if f.get("locked")}
    existing_ids = {f["id"] for f in existing}
    out, seen = [], set()
    for f in raw:
        if not isinstance(f, dict):
            bad("Invalid field")
        fid = f.get("id")
        if fid in locked:
            if fid not in seen:
                out.append(locked[fid])
                seen.add(fid)
            continue
        if not isinstance(fid, str) or fid not in existing_ids or fid in seen:
            fid = "f" + secrets.token_hex(4)
        ftype = f.get("type")
        if ftype not in CUSTOM_FIELD_TYPES:
            bad("Field type must be number, choice, yes/no or text")
        field = {"id": fid, "label": clean_str(f.get("label"), "Field name", 40), "type": ftype}
        if ftype == "number":
            field["unit"] = clean_str(f.get("unit"), "Unit", 12, required=False)
            dec = f.get("decimals", 1)
            try:
                dec = int(dec)
            except (TypeError, ValueError):
                dec = 1
            field["decimals"] = min(max(dec, 0), 3)
            for k in ("min", "max", "ref"):
                v = parse_num(f.get(k), k)
                if v is not None:
                    field[k] = v
        elif ftype == "choice":
            opts = f.get("options")
            if isinstance(opts, str):
                opts = opts.split(",")
            if not isinstance(opts, list):
                bad(f"Choices for '{field['label']}' are missing")
            clean = []
            for o in opts:
                o = clean_str(o if isinstance(o, str) else str(o), "Choice", 40, required=False)
                if o and o not in clean:
                    clean.append(o)
            if not clean:
                bad(f"Add at least one choice for '{field['label']}'")
            if len(clean) > 20:
                bad("At most 20 choices per field")
            field["options"] = clean
        if f.get("primary"):
            field["primary"] = True
        out.append(field)
        seen.add(fid)
    # Built-in locked fields can never be removed; missing ones go back to the front, in order.
    out = [f for fid, f in locked.items() if fid not in seen] + out
    if not out:
        bad("Add at least one field")
    if len(out) > 12:
        bad("At most 12 fields per tracker")
    primaries = [f for f in out if f.get("primary")]
    for f in primaries[1:]:
        f.pop("primary", None)
    return out


def validate_entry_data(conn, tracker, data, note):
    if not isinstance(data, dict):
        bad("Invalid entry")
    out = {}
    for f in tracker["fields"]:
        v = data.get(f["id"])
        if v is None or (isinstance(v, str) and v.strip() == ""):
            continue
        t, label = f["type"], f["label"]
        if t in ("number", "dose"):
            num = parse_num(v, label)
            if t == "number":
                if "min" in f and num < f["min"] or "max" in f and num > f["max"]:
                    lo = fmt.fmt_num(f.get("min")) or "…"
                    hi = fmt.fmt_num(f.get("max")) or "…"
                    bad(f"{label} must be between {lo} and {hi}")
            elif num <= 0 or num > 10000:
                bad("Amount is not valid")
            out[f["id"]] = num
        elif t == "choice":
            if not isinstance(v, str) or v not in f.get("options", []):
                bad(f"Pick a valid option for {label}")
            out[f["id"]] = v
        elif t == "bool":
            if not isinstance(v, bool):
                bad(f"{label} must be yes or no")
            out[f["id"]] = v
        elif t == "text":
            out[f["id"]] = clean_str(v, label, 2000)
        elif t == "medicine":
            try:
                mid = int(v)
            except (TypeError, ValueError):
                bad("Pick a medicine")
            if not conn.execute("SELECT 1 FROM medicines WHERE id = ?", (mid,)).fetchone():
                bad("Medicine not found")
            out[f["id"]] = mid
    if tracker["key"] == "medicine" and "medicine" not in out:
        bad("Pick a medicine")
    if not out and not note:
        bad("Fill in at least one value")
    return out


# --------------------------------------------------------------------------- auth routes

@app.get("/api/status")
def status(request: Request, conn=Depends(get_conn)):
    return {
        "setup_needed": not auth.pin_is_set(conn),
        "authed": auth.token_valid(conn, request.cookies.get(auth.COOKIE_NAME)),
        "version": APP_VERSION,
    }


def _secure_cookie(request: Request) -> bool:
    # Explicit opt-in for a TLS terminator that presents HTTP to the app.
    return request.url.scheme == "https" or os.getenv("COOKIE_SECURE", "").lower() in ("1", "true", "yes")


def _set_cookie(request: Request, response: Response, conn):
    response.set_cookie(
        auth.COOKIE_NAME, auth.make_token(conn), max_age=auth.COOKIE_MAX_AGE,
        secure=_secure_cookie(request), httponly=True, samesite="lax", path="/",
    )


@app.post("/api/setup")
async def setup(request: Request, response: Response, conn=Depends(get_conn)):
    data = await body(request)
    if auth.pin_is_set(conn):
        bad("A PIN is already set", 409)
    pin = data.get("pin")
    if not auth.valid_pin_format(pin):
        bad("The PIN must be 4–12 digits")
    auth.set_pin(conn, pin)
    _set_cookie(request, response, conn)
    return {"ok": True}


@app.post("/api/login")
async def login(request: Request, response: Response, conn=Depends(get_conn)):
    data = await body(request)
    wait = auth.lockout_remaining()
    if wait:
        bad(f"Too many wrong attempts. Try again in {wait} s.", 429)
    if not auth.check_pin(conn, data.get("pin")):
        auth.register_failure()
        bad("Wrong PIN", 401)
    auth.register_success()
    _set_cookie(request, response, conn)
    return {"ok": True}


@app.post("/api/logout")
def logout(request: Request, response: Response):
    response.delete_cookie(auth.COOKIE_NAME, path="/", secure=_secure_cookie(request),
                           httponly=True, samesite="lax")
    return {"ok": True}


@app.post("/api/pin")
async def change_pin(request: Request, response: Response, conn=Depends(require_auth)):
    data = await body(request)
    if not auth.check_pin(conn, data.get("old")):
        bad("Current PIN is wrong", 403)
    if not auth.valid_pin_format(data.get("new")):
        bad("The new PIN must be 4–12 digits")
    auth.set_pin(conn, data["new"])
    _set_cookie(request, response, conn)
    return {"ok": True}


# --------------------------------------------------------------------------- bootstrap

def used_fields(conn, tracker_id):
    return {row[0] for row in conn.execute(
        "SELECT DISTINCT j.key FROM entries e, json_each(e.data) j WHERE e.tracker_id = ?",
        (tracker_id,),
    )}


def medicine_used(conn, med_id):
    return conn.execute(
        "SELECT 1 FROM entries WHERE tracker_id = (SELECT id FROM trackers WHERE key = 'medicine')"
        " AND json_extract(data, '$.medicine') = ? LIMIT 1", (med_id,),
    ).fetchone() is not None


@app.get("/api/bootstrap")
def bootstrap(conn=Depends(require_auth)):
    trackers = all_trackers(conn)
    for t in trackers:
        t["used_fields"] = sorted(used_fields(conn, t["id"]))
    medicines = all_medicines(conn)
    for m in medicines:
        m["used"] = medicine_used(conn, m["id"])
    return {
        "kids": [db.kid_row(r) for r in conn.execute("SELECT * FROM kids ORDER BY id")],
        "trackers": trackers,
        "medicines": medicines,
        "kid_colors": KID_COLORS,
        "med_units": MED_UNITS,
        "version": APP_VERSION,
    }


# --------------------------------------------------------------------------- kids

def _kid_payload(data):
    color = data.get("color")
    if color not in KID_COLORS:
        bad("Pick a colour")
    return clean_str(data.get("name"), "Name", 40), color


@app.post("/api/kids")
async def create_kid(request: Request, conn=Depends(require_auth)):
    name, color = _kid_payload(await body(request))
    cur = conn.execute("INSERT INTO kids (name, color, created_at) VALUES (?,?,?)", (name, color, db.now_iso()))
    conn.commit()
    return load_kid(conn, cur.lastrowid)


@app.put("/api/kids/{kid_id}")
async def update_kid(kid_id: int, request: Request, conn=Depends(require_auth)):
    load_kid(conn, kid_id)
    name, color = _kid_payload(await body(request))
    conn.execute("UPDATE kids SET name = ?, color = ? WHERE id = ?", (name, color, kid_id))
    conn.commit()
    return load_kid(conn, kid_id)


@app.delete("/api/kids/{kid_id}")
def delete_kid(kid_id: int, conn=Depends(require_auth)):
    load_kid(conn, kid_id)
    conn.execute("DELETE FROM kids WHERE id = ?", (kid_id,))
    conn.commit()
    return {"ok": True}


# --------------------------------------------------------------------------- trackers

@app.post("/api/trackers")
async def create_tracker(request: Request, conn=Depends(require_auth)):
    data = await body(request)
    name = clean_str(data.get("name"), "Name", 40)
    emoji = clean_str(data.get("emoji") or "📌", "Emoji", 16)
    fields = validate_fields(data.get("fields"))
    order = conn.execute("SELECT COALESCE(MAX(sort_order), -1) + 1 FROM trackers").fetchone()[0]
    cur = conn.execute(
        "INSERT INTO trackers (name, emoji, fields, sort_order, created_at) VALUES (?,?,?,?,?)",
        (name, emoji, json.dumps(fields, ensure_ascii=False), order, db.now_iso()),
    )
    conn.commit()
    return load_tracker(conn, cur.lastrowid)


@app.put("/api/trackers/{tracker_id}")
async def update_tracker(tracker_id: int, request: Request, conn=Depends(require_auth)):
    data = await body(request)
    conn.execute("BEGIN IMMEDIATE")
    current = load_tracker(conn, tracker_id)
    name = clean_str(data.get("name"), "Name", 40)
    emoji = clean_str(data.get("emoji") or current["emoji"], "Emoji", 16)
    fields = validate_fields(data.get("fields", current["fields"]), existing=current["fields"])
    used = used_fields(conn, tracker_id)
    types = {f["id"]: f["type"] for f in fields}
    for f in current["fields"]:
        if f["id"] in used and types.get(f["id"]) != f["type"]:
            bad("Fields with saved values must keep their type. Add a new field instead.", 409)
    hidden = 1 if data.get("hidden") else 0
    conn.execute(
        "UPDATE trackers SET name = ?, emoji = ?, fields = ?, hidden = ? WHERE id = ?",
        (name, emoji, json.dumps(fields, ensure_ascii=False), hidden, tracker_id),
    )
    conn.commit()
    return load_tracker(conn, tracker_id)


@app.put("/api/trackers-order")
async def order_trackers(request: Request, conn=Depends(require_auth)):
    ids = (await body(request)).get("ids")
    if not isinstance(ids, list):
        bad("Invalid order")
    for i, tid in enumerate(ids):
        conn.execute("UPDATE trackers SET sort_order = ? WHERE id = ?", (i, int(tid)))
    conn.commit()
    return all_trackers(conn)


@app.delete("/api/trackers/{tracker_id}")
def delete_tracker(tracker_id: int, conn=Depends(require_auth)):
    t = load_tracker(conn, tracker_id)
    if t["key"]:
        bad("Built-in trackers can be hidden, but not deleted")
    conn.execute("DELETE FROM trackers WHERE id = ?", (tracker_id,))
    conn.commit()
    return {"ok": True}


# --------------------------------------------------------------------------- medicines

def _medicine_payload(data):
    unit = data.get("unit")
    if unit not in MED_UNITS:
        bad("Pick a unit")
    default_amount = parse_num(data.get("default_amount"), "Usual amount")
    interval = parse_num(data.get("min_interval_hours"), "Hours between doses")
    max24 = parse_num(data.get("max_per_24h"), "Max doses per 24 h")
    if default_amount is not None and default_amount <= 0:
        bad("Usual amount must be more than 0")
    if interval is not None and not (0 < interval <= 72):
        bad("Hours between doses must be between 0 and 72")
    if max24 is not None:
        if not (1 <= max24 <= 24) or not float(max24).is_integer():
            bad("Max doses per 24 h must be a whole number from 1 to 24")
        max24 = int(max24)
    return (clean_str(data.get("name"), "Name", 60), unit, default_amount, interval, max24,
            1 if data.get("hidden") else 0)


@app.post("/api/medicines")
async def create_medicine(request: Request, conn=Depends(require_auth)):
    vals = _medicine_payload(await body(request))
    cur = conn.execute(
        "INSERT INTO medicines (name, unit, default_amount, min_interval_hours, max_per_24h, hidden, created_at)"
        " VALUES (?,?,?,?,?,?,?)", (*vals, db.now_iso()),
    )
    conn.commit()
    return db.medicine_row(conn.execute("SELECT * FROM medicines WHERE id = ?", (cur.lastrowid,)).fetchone())


@app.put("/api/medicines/{med_id}")
async def update_medicine(med_id: int, request: Request, conn=Depends(require_auth)):
    vals = _medicine_payload(await body(request))
    conn.execute("BEGIN IMMEDIATE")
    row = conn.execute("SELECT unit FROM medicines WHERE id = ?", (med_id,)).fetchone()
    if not row:
        bad("Medicine not found", 404)
    if vals[1] != row["unit"] and medicine_used(conn, med_id):
        bad("This unit is used in saved entries. Hide this medicine and add a new one instead.", 409)
    conn.execute(
        "UPDATE medicines SET name=?, unit=?, default_amount=?, min_interval_hours=?, max_per_24h=?, hidden=?"
        " WHERE id = ?", (*vals, med_id),
    )
    conn.commit()
    return db.medicine_row(conn.execute("SELECT * FROM medicines WHERE id = ?", (med_id,)).fetchone())


@app.delete("/api/medicines/{med_id}")
def delete_medicine(med_id: int, conn=Depends(require_auth)):
    conn.execute("BEGIN IMMEDIATE")
    if medicine_used(conn, med_id):
        bad("This medicine is used in past entries. Hide it instead, so the history stays intact.", 409)
    conn.execute("DELETE FROM medicines WHERE id = ?", (med_id,))
    conn.commit()
    return {"ok": True}


# --------------------------------------------------------------------------- entries

def _query_entries(conn, kid_id=None, start=None, end=None, tracker_id=None, limit=500):
    sql, args = "SELECT * FROM entries WHERE 1=1", []
    if kid_id is not None:
        sql += " AND kid_id = ?"
        args.append(kid_id)
    if tracker_id is not None:
        sql += " AND tracker_id = ?"
        args.append(tracker_id)
    if start:
        sql += " AND ts >= ?"
        args.append(parse_ts(start))
    if end:
        sql += " AND ts <= ?"
        args.append(parse_ts(end))
    sql += " ORDER BY ts DESC, id DESC LIMIT ?"
    args.append(limit)
    return [db.entry_row(r) for r in conn.execute(sql, args)]


@app.get("/api/entries")
def list_entries(kid_id: int, start: str = None, end: str = None, tracker_id: int = None,
                 limit: int = 500, conn=Depends(require_auth)):
    return _query_entries(conn, kid_id, start, end, tracker_id, min(max(limit, 1), 5000))


def medicine_history(conn, kid_id):
    """Only the timing and amount data needed for this child's medicine sheet."""
    medicines = all_medicines(conn)
    events = [dict(r) for r in conn.execute(
        "SELECT id, ts, updated_at, json_extract(data, '$.medicine') AS medicine,"
        " json_extract(data, '$.dose') AS dose FROM entries WHERE kid_id = ?"
        " AND tracker_id = (SELECT id FROM trackers WHERE key = 'medicine')"
        " ORDER BY ts DESC, id DESC", (kid_id,),
    )]
    # Include the settings so a change to an interval or unit also requires review.
    signature = json.dumps([kid_id, medicines, events], sort_keys=True).encode()
    return {"kid_id": kid_id, "medicines": medicines, "events": events,
            "revision": hashlib.sha256(signature).hexdigest()}


@app.get("/api/kids/{kid_id}/medicine-history")
def get_medicine_history(kid_id: int, conn=Depends(require_auth)):
    conn.execute("BEGIN")
    load_kid(conn, kid_id)
    return medicine_history(conn, kid_id)


def check_medicine(conn, kid_id, tracker, data, values):
    if tracker["key"] != "medicine":
        return
    if not data.get("history_revision"):
        bad("Reload the app to check the latest medicine history.", 409)
    if data["history_revision"] != medicine_history(conn, kid_id)["revision"]:
        bad("Medicine history changed. Review the latest entries before saving.", 409)
    if "dose" not in values and data.get("amount_unknown") is not True:
        bad("Enter an amount or mark it as unknown.")


def checked_entry(conn, entry_id, expected):
    row = conn.execute("SELECT * FROM entries WHERE id = ?", (entry_id,)).fetchone()
    if not row:
        bad("This entry was deleted. Close the form and refresh.", 404)
    if not expected or expected != row["updated_at"]:
        bad("This entry changed on another device. Your changes were not saved. "
            "Copy any notes, close the form and refresh before editing again.", 409)
    return row


@app.post("/api/entries")
async def create_entry(request: Request, conn=Depends(require_auth)):
    data = await body(request)
    try:
        kid_id, tracker_id = int(data.get("kid_id")), int(data.get("tracker_id"))
    except (TypeError, ValueError):
        bad("Invalid entry")
    conn.execute("BEGIN IMMEDIATE")
    load_kid(conn, kid_id)
    tracker = load_tracker(conn, tracker_id)
    note = clean_str(data.get("note"), "Note", 2000, required=False)
    values = validate_entry_data(conn, tracker, data.get("data"), note)
    check_medicine(conn, kid_id, tracker, data, values)
    ts, now = entry_time(data.get("ts")), revision()
    cur = conn.execute(
        "INSERT INTO entries (kid_id, tracker_id, ts, data, note, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
        (kid_id, tracker_id, ts, json.dumps(values, ensure_ascii=False), note, now, now),
    )
    conn.commit()
    return db.entry_row(conn.execute("SELECT * FROM entries WHERE id = ?", (cur.lastrowid,)).fetchone())


@app.put("/api/entries/{entry_id}")
async def update_entry(entry_id: int, request: Request, conn=Depends(require_auth)):
    data = await body(request)
    conn.execute("BEGIN IMMEDIATE")
    row = checked_entry(conn, entry_id, data.get("revision"))
    tracker = load_tracker(conn, row["tracker_id"])
    note = clean_str(data.get("note"), "Note", 2000, required=False)
    values = validate_entry_data(conn, tracker, data.get("data"), note)
    check_medicine(conn, row["kid_id"], tracker, data, values)
    ts = row["ts"] if data.get("ts") == row["ts"] else entry_time(data.get("ts"))
    conn.execute(
        "UPDATE entries SET ts = ?, data = ?, note = ?, updated_at = ? WHERE id = ?",
        (ts, json.dumps(values, ensure_ascii=False), note, revision(), entry_id),
    )
    conn.commit()
    return db.entry_row(conn.execute("SELECT * FROM entries WHERE id = ?", (entry_id,)).fetchone())


@app.delete("/api/entries/{entry_id}")
def delete_entry(entry_id: int, revision: str = None, conn=Depends(require_auth)):
    conn.execute("BEGIN IMMEDIATE")
    checked_entry(conn, entry_id, revision)
    conn.execute("DELETE FROM entries WHERE id = ?", (entry_id,))
    conn.commit()
    return {"ok": True}


@app.get("/api/kids/{kid_id}/summary")
def kid_summary(kid_id: int, conn=Depends(require_auth)):
    load_kid(conn, kid_id)
    last = {}
    now = db.now_iso()
    for t in all_trackers(conn):
        r = conn.execute(
            "SELECT * FROM entries WHERE kid_id = ? AND tracker_id = ? AND ts <= ? ORDER BY ts DESC, id DESC LIMIT 1",
            (kid_id, t["id"], now),
        ).fetchone()
        if r:
            last[t["id"]] = db.entry_row(r)
    med_tracker = conn.execute("SELECT id FROM trackers WHERE key = 'medicine'").fetchone()["id"]
    since = (datetime.now(timezone.utc) - timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%SZ")
    meds = []
    for r in conn.execute(
        "SELECT json_extract(data, '$.medicine') AS mid, MAX(ts) AS last_ts, SUM(ts > ?) AS count_24h"
        " FROM entries WHERE kid_id = ? AND tracker_id = ? AND ts <= ? GROUP BY mid ORDER BY last_ts DESC",
        (since, kid_id, med_tracker, now),
    ):
        dose = conn.execute(
            "SELECT json_extract(data, '$.dose') FROM entries WHERE kid_id = ? AND tracker_id = ?"
            " AND json_extract(data, '$.medicine') = ? AND ts <= ? ORDER BY ts DESC, id DESC LIMIT 1",
            (kid_id, med_tracker, r["mid"], now),
        ).fetchone()[0]
        meds.append({"medicine_id": r["mid"], "last_ts": r["last_ts"], "last_dose": dose,
                     "count_24h": r["count_24h"] or 0})
    return {"last": last, "medicines": meds, "now": db.now_iso()}


# --------------------------------------------------------------------------- export

def _export_rows(conn, kid_id, start, end):
    kids = {k["id"]: k for k in (db.kid_row(r) for r in conn.execute("SELECT * FROM kids"))}
    if kid_id is not None and kid_id not in kids:
        bad("Child not found", 404)
    trackers = {t["id"]: t for t in all_trackers(conn)}
    meds = {m["id"]: m for m in all_medicines(conn)}
    entries = list(reversed(_query_entries(conn, kid_id, start, end, None, 100000)))
    return kids, trackers, meds, entries


def _filename(kids, kid_id, ext):
    who = kids[kid_id]["name"] if kid_id is not None else "all-kids"
    safe = "".join(c if c.isascii() and (c.isalnum() or c in "-_") else "-" for c in who)
    safe = safe.strip("-_") or f"child-{kid_id}"
    return f"health-log-{safe}-{datetime.now(fmt.TZ).strftime('%Y-%m-%d')}.{ext}"


@app.get("/api/export.csv")
def export_csv(kid_id: int = None, start: str = None, end: str = None, conn=Depends(require_auth)):
    kids, trackers, meds, entries = _export_rows(conn, kid_id, start, end)
    buf = io.StringIO()
    buf.write("﻿")  # BOM so Excel opens UTF-8 correctly
    w = csv.writer(buf, delimiter=";")
    w.writerow(["Date", "Time", "Child", "Type", "Details", "Note"])
    for e in entries:
        t = trackers[e["tracker_id"]]
        dt = fmt.local(e["ts"])
        w.writerow([fmt.fmt_date(dt), fmt.fmt_time(dt), kids[e["kid_id"]]["name"], t["name"],
                    fmt.describe(e, t, meds), e["note"]])
    name = _filename(kids, kid_id, "csv")
    return Response(buf.getvalue().encode("utf-8"), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.get("/api/export.pdf")
def export_pdf(kid_id: int, start: str = None, end: str = None, conn=Depends(require_auth)):
    from .pdf import build_report

    kids, trackers, meds, entries = _export_rows(conn, kid_id, start, end)
    pdf_bytes = build_report(kids[kid_id], trackers, meds, entries,
                             fmt.local(parse_ts(start)) if start else None,
                             fmt.local(parse_ts(end)) if end else None)
    name = _filename(kids, kid_id, "pdf")
    return StreamingResponse(io.BytesIO(pdf_bytes), media_type="application/pdf",
                             headers={"Content-Disposition": f'inline; filename="{name}"'})


# --------------------------------------------------------------------------- static frontend

@app.exception_handler(HTTPException)
async def http_error(_request: Request, exc: HTTPException):
    return JSONResponse({"error": exc.detail}, status_code=exc.status_code)


with open(os.path.join(STATIC_DIR, "index.html"), encoding="utf-8") as fh:
    INDEX_HTML = fh.read().replace("{{V}}", APP_VERSION)


@app.get("/", response_class=HTMLResponse)
def index():
    return HTMLResponse(INDEX_HTML)


@app.get("/healthz")
def healthz():
    return {"ok": True}


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.on_event("startup")
def startup():
    db.init_db()
    if os.environ.get("RESET_PIN", "").lower() in ("1", "true", "yes"):
        conn = db.connect()
        try:
            for k in ("pin_hash", "pin_salt"):
                db.delete_setting(conn, k)
            conn.commit()
        finally:
            conn.close()
