"""Formatting shared by CSV and PDF export (European style)."""
import os
from datetime import datetime
from zoneinfo import ZoneInfo

TZ = ZoneInfo(os.environ.get("APP_TZ") or os.environ.get("TZ") or "Europe/Berlin")


def parse_utc(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def local(ts: str) -> datetime:
    return parse_utc(ts).astimezone(TZ)


def fmt_date(dt: datetime) -> str:
    return dt.strftime("%d.%m.%Y")


def fmt_time(dt: datetime) -> str:
    return dt.strftime("%H:%M")


def fmt_num(value, decimals=None) -> str:
    if value is None:
        return ""
    if decimals is None:
        text = f"{float(value):.2f}".rstrip("0").rstrip(".")
    else:
        text = f"{float(value):.{int(decimals)}f}"
    return text.replace(".", ",")


def describe(entry: dict, tracker: dict, medicines: dict) -> str:
    """One-line human description of an entry, e.g. '38,5 °C · Ear'."""
    parts = []
    data = entry["data"]
    med = None
    for f in tracker["fields"]:
        v = data.get(f["id"])
        if v is None or v == "":
            continue
        t = f["type"]
        if t == "medicine":
            med = medicines.get(v)
            parts.append(med["name"] if med else "Unknown medicine")
        elif t == "dose":
            unit = med["unit"] if med else ""
            parts.append(f"{fmt_num(v)} {unit}".strip())
        elif t == "number":
            # A tracker may have been retyped before 1.1. Keep the original text readable.
            if type(v) not in (int, float):
                parts.append(f"{f['label']}: {v}")
                continue
            unit = f.get("unit") or ""
            text = fmt_num(v, f.get("decimals", 1))
            label = "" if f.get("primary") or len(tracker["fields"]) == 1 else f"{f['label']} "
            parts.append(f"{label}{text} {unit}".strip())
        elif t == "bool":
            parts.append(f"{f['label']}: {'yes' if v else 'no'}")
        elif t == "choice":
            parts.append(str(v) if f.get("primary") else f"{f['label']}: {v}")
        else:
            parts.append(str(v))
    if med and data.get("dose") is None:
        parts.append("amount unknown")
    return ", ".join(parts)
