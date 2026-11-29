"""Excel export: one reading per row, plus a summary sheet.

Derived values and the summary are real formulas, so the workbook stays
correct when someone deletes or edits rows in Excel. openpyxl cannot store
formula results, and previewers (iOS Quick Look, Gmail, Finder) show only
stored results, so the computed values are written into the sheet XML as
cached results too. Excel recalculates on open anyway.
"""
import datetime as dt
import io
import re
import statistics
import zipfile
from xml.sax.saxutils import escape

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo

import categories

FONT = "Arial"

LEVEL_FILL = {
    0: "E2F0D9",
    1: "FFF2CC",
    2: "FCE4D6",
    3: "F8CBAD",
    4: "E6A3A3",
}

TEXT = {
    "sv": {
        "sheet_readings": "Mätningar",
        "sheet_summary": "Sammanfattning",
        "title": "Blodtrycksmätningar",
        "period": "Period",
        "device": "Mätare",
        "created": "Skapad",
        "readings": "mätningar",
        "date": "Datum",
        "weekday": "Veckodag",
        "time": "Tid",
        "sys": "Systoliskt (mmHg)",
        "dia": "Diastoliskt (mmHg)",
        "bpm": "Puls (slag/min)",
        "pp": "Pulstryck (mmHg)",
        "map": "Medelartärtryck (mmHg)",
        "category": "Klassificering",
        "notes": "Anmärkning",
        "irregular_pulse": "Oregelbunden puls",
        "body_movement": "Rörelse under mätningen",
        "cuff_loose": "Manschetten satt för löst",
        "improper_position": "Fel mätställning",
        "clock": "Mätarens klocka var inte ställd – tid enligt Home Assistant",
        "summary_title": "Sammanfattning",
        "count": "Antal mätningar",
        "days": "Dagar med mätningar",
        "measure": "Mått",
        "mean": "Medel",
        "sd": "Standardavvikelse",
        "min": "Lägst",
        "max": "Högst",
        "per_day": "Per dag",
        "n": "Antal",
        "mean_sys": "Medel sys",
        "mean_dia": "Medel dia",
        "mean_bpm": "Medel puls",
        "max_sys": "Högst sys",
        "min_sys": "Lägst sys",
        "by_category": "Fördelning per klassificering",
        "share": "Andel",
        "notes_title": "Om uppgifterna",
        "note_map": "Medelartärtryck beräknat som diastoliskt + (systoliskt − diastoliskt) / 3.",
        "note_category": "Klassificering av enskilda mätningar enligt {scheme}; högsta träffade kategori gäller. Gränsvärdena avser mottagningsmätning – för hemmätning används ofta ≥ 135/85 mmHg som gräns för förhöjt tryck (ESC/ESH).",
        "note_clock": "Rader markerade med att klockan inte var ställd har tidpunkten då Home Assistant tog emot mätningen.",
        "note_source": "Källa: Omron-blodtrycksmätare via Home Assistant (Blodtrycksstatistik).",
        "weekdays": ("mån", "tis", "ons", "tor", "fre", "lör", "sön"),
        "months": ("jan", "feb", "mar", "apr", "maj", "jun", "jul", "aug", "sep", "okt", "nov", "dec"),
        "filename": "Blodtryck",
    },
    "en": {
        "sheet_readings": "Readings",
        "sheet_summary": "Summary",
        "title": "Blood pressure readings",
        "period": "Period",
        "device": "Monitor",
        "created": "Created",
        "readings": "readings",
        "date": "Date",
        "weekday": "Weekday",
        "time": "Time",
        "sys": "Systolic (mmHg)",
        "dia": "Diastolic (mmHg)",
        "bpm": "Pulse (bpm)",
        "pp": "Pulse pressure (mmHg)",
        "map": "Mean arterial pressure (mmHg)",
        "category": "Classification",
        "notes": "Notes",
        "irregular_pulse": "Irregular heartbeat",
        "body_movement": "Body movement",
        "cuff_loose": "Cuff too loose",
        "improper_position": "Improper position",
        "clock": "Monitor clock was not set – time from Home Assistant",
        "summary_title": "Summary",
        "count": "Number of readings",
        "days": "Days with readings",
        "measure": "Measure",
        "mean": "Mean",
        "sd": "Standard deviation",
        "min": "Lowest",
        "max": "Highest",
        "per_day": "Per day",
        "n": "Count",
        "mean_sys": "Mean sys",
        "mean_dia": "Mean dia",
        "mean_bpm": "Mean pulse",
        "max_sys": "Highest sys",
        "min_sys": "Lowest sys",
        "by_category": "Distribution by classification",
        "share": "Share",
        "notes_title": "About the data",
        "note_map": "Mean arterial pressure computed as diastolic + (systolic − diastolic) / 3.",
        "note_category": "Single readings classified by {scheme}; the highest matching category applies. Thresholds are for office measurement – home measurement commonly uses ≥ 135/85 mmHg (ESC/ESH).",
        "note_clock": "Rows marked as having an unset clock use the time Home Assistant received the reading.",
        "note_source": "Source: Omron blood pressure monitor via Home Assistant (Blodtrycksstatistik).",
        "weekdays": ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"),
        "months": ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"),
        "filename": "Blood pressure",
    },
}

FLAG_KEYS = ("irregular_pulse", "body_movement", "cuff_loose", "improper_position")


def texts(lang):
    return TEXT.get(lang, TEXT["en"])


def long_date(day, lang):
    tx = texts(lang)
    return f"{day.day} {tx['months'][day.month - 1]} {day.year}"


def filename(start_day, end_day, lang):
    return f"{texts(lang)['filename']} {start_day.isoformat()} – {end_day.isoformat()}.xlsx"


def notes_for(reading, lang):
    tx = texts(lang)
    parts = [tx[k] for k in FLAG_KEYS if reading.get(k)]
    if not reading.get("clock_ok", 1):
        parts.append(tx["clock"])
    return "; ".join(parts)


class _Cache:
    """Cached results for formula cells, per sheet: {sheet_title: {ref: value}}."""

    def __init__(self):
        self.values = {}

    def put(self, ws, ref, formula, value):
        ws[ref] = formula
        if value is not None:
            self.values.setdefault(ws.title, {})[ref] = value


def build(readings, start_day, end_day, lang, scheme, tz, now=None):
    """Return (bytes, filename). ``readings`` are db rows, oldest first."""
    tx = texts(lang)
    now = now or dt.datetime.now(tz)
    cache = _Cache()
    wb = Workbook()
    ws = wb.active
    ws.title = tx["sheet_readings"]

    base = Font(name=FONT, size=10)
    bold = Font(name=FONT, size=10, bold=True)
    head = Font(name=FONT, size=10, bold=True, color="FFFFFF")
    head_fill = PatternFill("solid", fgColor="1F4E79")
    title_font = Font(name=FONT, size=15, bold=True, color="1F4E79")
    sub_font = Font(name=FONT, size=10, color="595959")
    thin = Side(style="thin", color="BFBFBF")
    center = Alignment(horizontal="center", vertical="center")
    left = Alignment(horizontal="left", vertical="center")
    wrap = Alignment(horizontal="left", vertical="center", wrap_text=True)

    devices = sorted({r.get("device_name") or "Omron" for r in readings})
    period = f"{long_date(start_day, lang)} – {long_date(end_day, lang)}"
    ws["A1"] = tx["title"]
    ws["A1"].font = title_font
    sub = [f"{tx['period']}: {period}", f"{len(readings)} {tx['readings']}"]
    if devices:
        sub.append(f"{tx['device']}: {', '.join(devices)}")
    sub.append(f"{tx['created']}: {now.strftime('%Y-%m-%d %H:%M')}")
    ws["A2"] = "  ·  ".join(sub)
    ws["A2"].font = sub_font
    ws.row_dimensions[1].height = 24

    headers = [
        tx["date"], tx["weekday"], tx["time"], tx["sys"], tx["dia"], tx["bpm"],
        tx["pp"], tx["map"],
    ]
    with_category = scheme in categories.SCHEMES and scheme != "none"
    if with_category:
        headers.append(f"{tx['category']} ({categories.SCHEME_NAMES[lang if lang in categories.SCHEME_NAMES else 'en'][scheme]})")
    headers.append(tx["notes"])
    header_row = 4
    for col, name in enumerate(headers, start=1):
        cell = ws.cell(row=header_row, column=col, value=name)
        cell.font = head
        cell.fill = head_fill
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[header_row].height = 30

    first = header_row + 1
    rows = []
    for i, r in enumerate(readings):
        row = first + i
        local = dt.datetime.fromisoformat(r["taken_at"].replace("Z", "+00:00")).astimezone(tz)
        day = local.date()
        clock = dt.time(local.hour, local.minute, local.second)
        category = categories.classify(scheme, r["sys"], r["dia"]) if with_category else None
        rows.append({"day": day, "time": clock, **r, "category": category})
        ws.cell(row=row, column=1, value=day).number_format = "yyyy-mm-dd"
        ws.cell(row=row, column=2, value=tx["weekdays"][day.weekday()])
        ws.cell(row=row, column=3, value=clock).number_format = "hh:mm"
        ws.cell(row=row, column=4, value=r["sys"])
        ws.cell(row=row, column=5, value=r["dia"])
        ws.cell(row=row, column=6, value=r["bpm"])
        cache.put(ws, f"G{row}", f"=D{row}-E{row}", r["sys"] - r["dia"])
        cache.put(
            ws, f"H{row}", f"=ROUND(E{row}+(D{row}-E{row})/3,0)",
            _round_half_up(r["dia"] + (r["sys"] - r["dia"]) / 3),
        )
        col = 9
        if with_category:
            cell = ws.cell(row=row, column=col, value=categories.label(category, lang))
            cell.fill = PatternFill("solid", fgColor=LEVEL_FILL[categories.LEVEL[category]])
            col += 1
        ws.cell(row=row, column=col, value=notes_for(r, lang) or None)

    last = first + len(readings) - 1
    ncols = len(headers)
    for row in ws.iter_rows(min_row=first, max_row=max(last, first - 1), max_col=ncols):
        for cell in row:
            cell.font = base
            cell.border = Border(bottom=thin)
            cell.alignment = center if cell.column <= 8 else wrap
        row[3].font = bold  # systolic
        row[4].font = bold  # diastolic

    if readings:
        table = Table(
            displayName="Matningar",
            ref=f"A{header_row}:{get_column_letter(ncols)}{last}",
        )
        table.tableStyleInfo = TableStyleInfo(
            name="TableStyleLight1", showRowStripes=True, showColumnStripes=False
        )
        ws.add_table(table)

    widths = [12, 9, 7, 11, 11, 10, 11, 16]
    if with_category:
        widths.append(24)
    widths.append(46)
    for col, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(col)].width = width

    ws.freeze_panes = ws.cell(row=first, column=1)
    ws.sheet_view.showGridLines = False
    ws.print_title_rows = f"{header_row}:{header_row}"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_options.horizontalCentered = True
    ws.page_margins.left = ws.page_margins.right = 0.4
    ws.oddFooter.center.text = "&P / &N"
    ws.oddFooter.center.font = FONT
    ws.oddHeader.left.text = f"{tx['title']} · {period}"
    ws.oddHeader.left.font = FONT

    _summary(wb, cache, rows, tx, lang, scheme, with_category, period, first, last,
             base, bold, head, head_fill, title_font, sub_font, thin)

    wb.calculation.fullCalcOnLoad = True
    buf = io.BytesIO()
    wb.save(buf)
    return _inject_cached(buf.getvalue(), wb, cache), filename(start_day, end_day, lang)


def _round_half_up(x):
    # Excel's ROUND rounds halves away from zero; Python's round() does not
    return int(x + 0.5) if x >= 0 else -int(-x + 0.5)


def _summary(wb, cache, rows, tx, lang, scheme, with_category, period, first, last,
             base, bold, head, head_fill, title_font, sub_font, thin):
    ws = wb.create_sheet(tx["sheet_summary"])
    src = f"'{tx['sheet_readings']}'"
    ws["A1"] = tx["summary_title"]
    ws["A1"].font = title_font
    ws["A2"] = f"{tx['period']}: {period}"
    ws["A2"].font = sub_font
    ws.sheet_view.showGridLines = False
    ws.row_dimensions[1].height = 24

    def header(row, labels):
        for col, text in enumerate(labels, start=1):
            c = ws.cell(row=row, column=col, value=text)
            c.font = head
            c.fill = head_fill
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    def style(row, ncols, number_format=None):
        for col in range(1, ncols + 1):
            c = ws.cell(row=row, column=col)
            c.font = bold if col == 1 else base
            c.border = Border(bottom=thin)
            c.alignment = Alignment(horizontal="left" if col == 1 else "center", vertical="center")
            if number_format and col > 1:
                c.number_format = number_format

    n = len(rows)
    has = n > 0
    rng = lambda col: f"{src}!${col}${first}:${col}${max(last, first)}"
    days = sorted({r["day"] for r in rows})

    row = 4
    ws.cell(row=row, column=1, value=tx["count"])
    cache.put(ws, f"B{row}", f"=COUNT({rng('D')})", n)
    style(row, 2)
    row += 1
    ws.cell(row=row, column=1, value=tx["days"])
    if has:
        cache.put(ws, f"B{row}", f"=SUMPRODUCT(1/COUNTIF({rng('A')},{rng('A')}))", len(days))
    else:
        ws.cell(row=row, column=2, value=0)
    style(row, 2)

    row += 2
    header(row, [tx["measure"], tx["mean"], tx["sd"], tx["min"], tx["max"]])
    measures = (("D", "sys", "sys"), ("E", "dia", "dia"), ("F", "bpm", "bpm"),
                ("G", "pp", None), ("H", "map", None))
    for col, key, field in measures:
        row += 1
        if field:
            values = [r[field] for r in rows if r.get(field) is not None]
        elif key == "pp":
            values = [r["sys"] - r["dia"] for r in rows]
        else:
            values = [_round_half_up(r["dia"] + (r["sys"] - r["dia"]) / 3) for r in rows]
        ws.cell(row=row, column=1, value=tx[key])
        if values:
            cache.put(ws, f"B{row}", f"=AVERAGE({rng(col)})", statistics.fmean(values))
            sd = statistics.stdev(values) if len(values) > 1 else None
            if sd is not None:
                cache.put(ws, f"C{row}", f"=STDEV({rng(col)})", sd)
            else:
                ws.cell(row=row, column=3, value="–")
            cache.put(ws, f"D{row}", f"=MIN({rng(col)})", min(values))
            cache.put(ws, f"E{row}", f"=MAX({rng(col)})", max(values))
        else:
            for c in range(2, 6):
                ws.cell(row=row, column=c, value="–")
        style(row, 5)
        ws.cell(row=row, column=2).number_format = "0.0"
        ws.cell(row=row, column=3).number_format = "0.0"
        ws.cell(row=row, column=4).number_format = "0"
        ws.cell(row=row, column=5).number_format = "0"

    if with_category and has:
        row += 2
        ws.cell(row=row, column=1, value=tx["by_category"]).font = bold
        row += 1
        header(row, [tx["category"], tx["n"], tx["share"]])
        for key in categories.order(scheme):
            row += 1
            label = categories.label(key, lang)
            count = sum(1 for r in rows if r["category"] == key)
            ws.cell(row=row, column=1, value=label)
            cache.put(ws, f"B{row}", f'=COUNTIF({rng("I")},A{row})', count)
            cache.put(ws, f"C{row}", f"=IF($B$4=0,0,B{row}/$B$4)", count / n)
            style(row, 3)
            ws.cell(row=row, column=1).fill = PatternFill(
                "solid", fgColor=LEVEL_FILL[categories.LEVEL[key]]
            )
            ws.cell(row=row, column=3).number_format = "0%"

    if has:
        row += 2
        ws.cell(row=row, column=1, value=tx["per_day"]).font = bold
        row += 1
        header(row, [tx["date"], tx["n"], tx["mean_sys"], tx["mean_dia"], tx["mean_bpm"],
                     tx["max_sys"], tx["min_sys"]])
        for day in days:
            row += 1
            todays = [r for r in rows if r["day"] == day]
            c = ws.cell(row=row, column=1, value=day)
            c.number_format = "yyyy-mm-dd"
            a, d, s, f = f"A{row}", rng("A"), rng("D"), rng("E")
            cache.put(ws, f"B{row}", f"=COUNTIF({d},{a})", len(todays))
            cache.put(ws, f"C{row}", f"=AVERAGEIF({d},{a},{s})",
                      statistics.fmean(r["sys"] for r in todays))
            cache.put(ws, f"D{row}", f"=AVERAGEIF({d},{a},{f})",
                      statistics.fmean(r["dia"] for r in todays))
            pulses = [r["bpm"] for r in todays if r.get("bpm") is not None]
            cache.put(ws, f"E{row}", f"=IFERROR(AVERAGEIF({d},{a},{rng('F')}),\"–\")",
                      statistics.fmean(pulses) if pulses else None)
            cache.put(ws, f"F{row}", f"=_xlfn.MAXIFS({s},{d},{a})",
                      max(r["sys"] for r in todays))
            cache.put(ws, f"G{row}", f"=_xlfn.MINIFS({s},{d},{a})",
                      min(r["sys"] for r in todays))
            style(row, 7, "0.0")
            ws.cell(row=row, column=1).number_format = "yyyy-mm-dd"
            ws.cell(row=row, column=2).number_format = "0"
            ws.cell(row=row, column=6).number_format = "0"
            ws.cell(row=row, column=7).number_format = "0"

    row += 2
    ws.cell(row=row, column=1, value=tx["notes_title"]).font = bold
    notes = [tx["note_map"]]
    if with_category:
        notes.append(tx["note_category"].format(scheme=categories.SCHEME_NAMES["en"][scheme]))
    if any(not r.get("clock_ok", 1) for r in rows):
        notes.append(tx["note_clock"])
    notes.append(tx["note_source"])
    for note in notes:
        row += 1
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=7)
        c = ws.cell(row=row, column=1, value=note)
        c.font = Font(name=FONT, size=9, color="595959")
        c.alignment = Alignment(wrap_text=True, vertical="top")
        ws.row_dimensions[row].height = 26 if len(note) > 95 else 14

    for col, width in zip("ABCDEFG", (30, 12, 19, 12, 12, 12, 12)):
        ws.column_dimensions[col].width = width
    ws.page_setup.orientation = "portrait"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True


_CELL = re.compile(r'<c r="([A-Z]+[0-9]+)"([^>]*)><f>(.*?)</f><v\s*/?>(?:</v>)?</c>', re.S)


def _inject_cached(data, wb, cache):
    """Write cached formula results into the saved workbook's sheet XML."""
    sheet_files = {
        ws.title: f"xl/worksheets/sheet{i}.xml" for i, ws in enumerate(wb.worksheets, start=1)
    }
    by_file = {sheet_files[title]: vals for title, vals in cache.values.items()}
    src = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            content = src.read(item.filename)
            values = by_file.get(item.filename)
            if values:
                xml = content.decode("utf-8")

                def repl(m):
                    ref, attrs, formula = m.group(1), m.group(2), m.group(3)
                    if ref not in values:
                        return m.group(0)
                    value = values[ref]
                    if isinstance(value, str):
                        attrs = re.sub(r'\s*t="[^"]*"', "", attrs) + ' t="str"'
                        return f'<c r="{ref}"{attrs}><f>{formula}</f><v>{escape(value)}</v></c>'
                    return f'<c r="{ref}"{attrs}><f>{formula}</f><v>{repr(float(value)) if isinstance(value, float) else value}</v></c>'

                xml = _CELL.sub(repl, xml)
                content = xml.encode("utf-8")
            dst.writestr(item, content)
    return out.getvalue()
