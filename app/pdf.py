"""PDF report for the paediatrician (A4, charts + entry table)."""
import io
import math
import os
import re
from collections import OrderedDict, defaultdict
from datetime import datetime

from reportlab.graphics.shapes import Circle, Drawing, Line, PolyLine, Rect, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from . import fmt

FONT, FONT_BOLD = "Helvetica", "Helvetica-Bold"
_DEJAVU = "/usr/share/fonts/truetype/dejavu/"
if os.path.exists(_DEJAVU + "DejaVuSans.ttf"):
    pdfmetrics.registerFont(TTFont("DejaVu", _DEJAVU + "DejaVuSans.ttf"))
    pdfmetrics.registerFont(TTFont("DejaVu-Bold", _DEJAVU + "DejaVuSans-Bold.ttf"))
    FONT, FONT_BOLD = "DejaVu", "DejaVu-Bold"

_DEVANAGARI = "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf"
if os.path.exists(_DEVANAGARI):
    pdfmetrics.registerFont(TTFont("Devanagari", _DEVANAGARI))

INK = colors.HexColor("#1F2328")
MUTED = colors.HexColor("#6B7280")
RULE = colors.HexColor("#E5E7EB")
ACCENT = colors.HexColor("#2F6FDB")
REF = colors.HexColor("#D9534F")

STYLES = {
    "title": ParagraphStyle("title", shaping=True, fontName=FONT_BOLD, fontSize=18, leading=22, textColor=INK),
    "sub": ParagraphStyle("sub", fontName=FONT, fontSize=9.5, leading=13, textColor=MUTED),
    "h2": ParagraphStyle("h2", fontName=FONT_BOLD, fontSize=12, leading=16, textColor=INK,
                         spaceBefore=10, spaceAfter=4),
    "cell": ParagraphStyle("cell", fontName=FONT, fontSize=8.8, leading=11.5, textColor=INK),
    "cellm": ParagraphStyle("cellm", fontName=FONT, fontSize=8.8, leading=11.5, textColor=MUTED),
    "day": ParagraphStyle("day", fontName=FONT_BOLD, fontSize=9.5, leading=12, textColor=INK),
}


def _esc(text: str) -> str:
    return (text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _name(text):
    escaped = _esc(text)
    if os.path.exists(_DEVANAGARI):
        return re.sub(r"[\u0900-\u097f\u200c\u200d]+", r'<font name="Devanagari">\g<0></font>', escaped)
    return escaped


def _nice_step(span, target):
    raw = span / target
    mag = 10 ** math.floor(math.log10(raw))
    norm = raw / mag
    return (1 if norm <= 1 else 2 if norm <= 2 else 5 if norm <= 5 else 10) * mag


def _chart(title, unit, decimals, points, ref=None, meds=(), width=170 * mm, height=58 * mm):
    """Simple time-series line chart. points: list of (datetime, value); meds: datetimes of doses."""
    d = Drawing(width, height)
    left, right, top, bottom = 34, 8, 16, 30 if meds else 22
    pw, ph = width - left - right, height - top - bottom
    vals = [v for _, v in points]
    lo, hi = min(vals), max(vals)
    if ref is not None and lo - 2 <= ref <= hi + 2:
        lo, hi = min(lo, ref), max(hi, ref)
    min_span = 1 if decimals else 4
    if hi - lo < min_span:
        mid = (hi + lo) / 2
        lo, hi = mid - min_span / 2, mid + min_span / 2
    step = _nice_step(hi - lo, 4)
    lo, hi = math.floor(lo / step) * step, math.ceil(hi / step) * step
    tick_dec = 0 if step >= 1 else len(f"{step:g}".split(".")[1])
    t0, t1 = points[0][0].timestamp(), points[-1][0].timestamp()
    if meds:
        t0, t1 = min(t0, meds[0].timestamp()), max(t1, meds[-1].timestamp())
    span = max(t1 - t0, 1)

    def x(t):
        return left + (t.timestamp() - t0) / span * pw if t1 > t0 else left + pw / 2

    def y(v):
        return bottom + (v - lo) / (hi - lo) * ph

    d.add(String(0, height - 10, f"{title} ({unit})" if unit else title, fontName=FONT_BOLD, fontSize=9,
                 fillColor=INK))
    v = lo
    while v <= hi + step / 2:
        yy = y(v)
        d.add(Line(left, yy, left + pw, yy, strokeColor=RULE, strokeWidth=0.5))
        d.add(String(left - 4, yy - 3, fmt.fmt_num(v, tick_dec), fontName=FONT, fontSize=7,
                     fillColor=MUTED, textAnchor="end"))
        v += step
    if meds:
        my = 6
        d.add(Rect(left + pw - 68, height - 10, 5, 5, rx=1.2, ry=1.2, fillColor=MUTED, strokeColor=None))
        d.add(String(left + pw, height - 9.5, "Medicine given", fontName=FONT, fontSize=7, fillColor=MUTED,
                     textAnchor="end"))
        for t in meds:
            d.add(Rect(x(t) - 2.5, my - 2.5, 5, 5, rx=1.2, ry=1.2, fillColor=MUTED, strokeColor=None))
    if ref is not None and lo <= ref <= hi:
        d.add(Line(left, y(ref), left + pw, y(ref), strokeColor=REF, strokeWidth=0.8, strokeDashArray=[3, 2]))
        d.add(String(left + pw, y(ref) + 2, fmt.fmt_num(ref, decimals), fontName=FONT, fontSize=7,
                     fillColor=REF, textAnchor="end"))
    # x labels: first, middle, last point
    for t in {points[0][0], points[len(points) // 2][0], points[-1][0]}:
        d.add(String(x(t), bottom - 12, t.strftime("%d.%m. %H:%M"), fontName=FONT, fontSize=7, fillColor=MUTED,
                     textAnchor="middle"))
    coords = []
    for t, v in points:
        coords += [x(t), y(v)]
    if len(points) > 1:
        d.add(PolyLine(coords, strokeColor=ACCENT, strokeWidth=1.4))
    for t, v in points:
        d.add(Circle(x(t), y(v), 2.6, fillColor=ACCENT, strokeColor=colors.white, strokeWidth=0.8))
    return d


def build_report(kid, trackers, meds, entries, start=None, end=None) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
                            topMargin=16 * mm, bottomMargin=16 * mm,
                            title=f"Health log – {kid['name']}", author="Kids Health Log")
    story = [Paragraph(f"Health log – {_name(kid['name'])}", STYLES["title"])]

    if entries:
        first, last = fmt.local(entries[0]["ts"]), fmt.local(entries[-1]["ts"])
    else:
        first = last = None
    period_from = start or first
    period_to = end or last
    period = (f"{fmt.fmt_date(period_from)} – {fmt.fmt_date(period_to)}"
              if period_from and period_to else "No entries")
    story.append(Paragraph(
        f"Period: {period} &nbsp;·&nbsp; {len(entries)} entries &nbsp;·&nbsp; "
        f"Created {fmt.fmt_date(datetime.now(fmt.TZ))} {fmt.fmt_time(datetime.now(fmt.TZ))}",
        STYLES["sub"]))
    story.append(Spacer(1, 6))

    if not entries:
        story.append(Paragraph("There are no entries in this period.", STYLES["cell"]))
        doc.build(story)
        return buf.getvalue()

    # Charts for every number field that has at least two values.
    series = OrderedDict()
    for t in sorted(trackers.values(), key=lambda t: t["sort_order"]):
        for f in t["fields"]:
            if f["type"] == "number":
                series[(t["id"], f["id"])] = (t, f, [])
    for e in entries:
        for (tid, fid), (_t, _f, pts) in series.items():
            if e["tracker_id"] == tid and isinstance(e["data"].get(fid), (int, float)):
                pts.append((fmt.local(e["ts"]), float(e["data"][fid])))
    charts = [(t, f, pts) for t, f, pts in series.values() if len(pts) >= 2]
    med_tracker = next((t for t in trackers.values() if t["key"] == "medicine"), None)
    med_times = [fmt.local(e["ts"]) for e in entries if med_tracker and e["tracker_id"] == med_tracker["id"]]
    if charts:
        story.append(Paragraph("Charts", STYLES["h2"]))
        for t, f, pts in charts:
            title = t["name"] if f.get("primary") or f["label"] == t["name"] else f"{t['name']} – {f['label']}"
            story.append(_chart(title, f.get("unit", ""), f.get("decimals", 1), pts, f.get("ref"), med_times))
            story.append(Spacer(1, 4))

    # Medicine summary
    med_counts = defaultdict(lambda: {"count": 0, "total": 0.0, "missing": 0, "last": None})
    for e in entries:
        if med_tracker and e["tracker_id"] == med_tracker["id"]:
            m = med_counts[e["data"].get("medicine")]
            m["count"] += 1
            if e["data"].get("dose") is None:
                m["missing"] += 1
            else:
                m["total"] += e["data"]["dose"]
            m["last"] = fmt.local(e["ts"])
    if med_counts:
        rows = [["Medicine", "Doses", "Total", "Last given"]]
        for mid, m in med_counts.items():
            med = meds.get(mid)
            unit = med["unit"] if med else ""
            total = f"{fmt.fmt_num(m['total'])} {unit}".strip()
            if m["missing"]:
                total = f"Incomplete ({m['missing']} unknown)"
            rows.append([
                Paragraph(_esc(med["name"] if med else "Unknown"), STYLES["cell"]),
                str(m["count"]),
                Paragraph(_esc(total), STYLES["cell"]),
                f"{fmt.fmt_date(m['last'])} {fmt.fmt_time(m['last'])}",
            ])
        tbl = Table(rows, colWidths=[70 * mm, 22 * mm, 34 * mm, 48 * mm])
        tbl.setStyle(TableStyle([
            ("FONT", (0, 0), (-1, 0), FONT_BOLD, 8.8),
            ("FONT", (0, 1), (-1, -1), FONT, 8.8),
            ("TEXTCOLOR", (0, 0), (-1, -1), INK),
            ("LINEBELOW", (0, 0), (-1, 0), 0.8, INK),
            ("LINEBELOW", (0, 1), (-1, -1), 0.4, RULE),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]))
        story.append(KeepTogether([Paragraph("Medicines given", STYLES["h2"]), tbl]))

    # All entries, grouped by day
    story.append(Paragraph("All entries", STYLES["h2"]))
    rows, style = [["Time", "Type", "Details", "Note"]], [
        ("FONT", (0, 0), (-1, 0), FONT_BOLD, 8.8),
        ("LINEBELOW", (0, 0), (-1, 0), 0.8, INK),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3),
    ]
    current_day = None
    weekday = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    for e in entries:
        dt = fmt.local(e["ts"])
        day = fmt.fmt_date(dt)
        if day != current_day:
            current_day = day
            rows.append([Paragraph(f"{weekday[dt.weekday()]} {day}", STYLES["day"]), "", "", ""])
            r = len(rows) - 1
            style += [("SPAN", (0, r), (-1, r)), ("BACKGROUND", (0, r), (-1, r), colors.HexColor("#F3F4F6")),
                      ("TOPPADDING", (0, r), (-1, r), 4), ("BOTTOMPADDING", (0, r), (-1, r), 4)]
        t = trackers[e["tracker_id"]]
        rows.append([
            Paragraph(fmt.fmt_time(dt), STYLES["cell"]),
            Paragraph(_esc(t["name"]), STYLES["cell"]),
            Paragraph(_esc(fmt.describe(e, t, meds)), STYLES["cell"]),
            Paragraph(_esc(e["note"]), STYLES["cellm"]),
        ])
        style.append(("LINEBELOW", (0, len(rows) - 1), (-1, len(rows) - 1), 0.3, RULE))
    tbl = Table(rows, colWidths=[16 * mm, 28 * mm, 72 * mm, 58 * mm], repeatRows=1)
    tbl.setStyle(TableStyle(style))
    story.append(tbl)

    def footer(canvas, _doc):
        canvas.saveState()
        canvas.setFont(FONT, 7.5)
        canvas.setFillColor(MUTED)
        label = Paragraph(f"Health log – {_name(kid['name'])}",
                          ParagraphStyle("footer", fontName=FONT, fontSize=7.5, shaping=True, textColor=MUTED))
        label.wrap(145 * mm, 10 * mm)
        label.drawOn(canvas, 18 * mm, 8 * mm)
        canvas.drawRightString(A4[0] - 18 * mm, 9 * mm, f"Page {canvas.getPageNumber()}")
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()
