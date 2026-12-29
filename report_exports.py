"""The admin reports as Excel files. Each file holds all months, with one table per sheet.

An .xlsx file is a zip of XML files, so the standard library is enough to write it.
"""

import re
from datetime import date
from io import BytesIO
from xml.sax.saxutils import escape, quoteattr
from zipfile import ZIP_DEFLATED, ZipFile

from reports import (
    INCOME_TYPES,
    get_best_trainer_report,
    get_income_months,
    get_income_report,
    get_new_member_years,
    get_new_members_report,
    get_special_workout_years,
    get_special_workouts_report,
    get_taught_months,
)

# Column kinds and their position in the cellXfs list of STYLES_XML. Style 1 is the header row.
CELL_STYLES = {"text": 0, "number": 2, "money": 3, "month": 4, "day": 5}
EXCEL_DAY_ZERO = date(1899, 12, 30)

XML_HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE_NS = "http://schemas.openxmlformats.org/package/2006"
CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml"

STYLES_XML = f"""{XML_HEAD}<styleSheet xmlns="{MAIN_NS}">
<numFmts count="3">
<numFmt numFmtId="164" formatCode="&quot;₪&quot;#,##0.00"/>
<numFmt numFmtId="165" formatCode="[$-409]mmmm\\ yyyy"/>
<numFmt numFmtId="166" formatCode="dd/mm/yyyy"/>
</numFmts>
<fonts count="2">
<font><sz val="11"/><name val="Calibri"/></font>
<font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>
</fonts>
<fills count="3">
<fill><patternFill patternType="none"/></fill>
<fill><patternFill patternType="gray125"/></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FF4A2C73"/></patternFill></fill>
</fills>
<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="6">
<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/>
<xf numFmtId="1" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
<xf numFmtId="165" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1" applyAlignment="1"><alignment horizontal="left"/></xf>
<xf numFmtId="166" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
</cellXfs>
</styleSheet>"""


def _cell(reference, value, kind):
    if kind == "text":
        # Always stored as text, so a name that starts with "=" can never run as a formula.
        text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", str(value))
        return f'<c r="{reference}" t="inlineStr"><is><t xml:space="preserve">{escape(text)}</t></is></c>'
    if kind in ("month", "day"):
        value = (date.fromisoformat(f"{value}-01" if kind == "month" else str(value)[:10]) - EXCEL_DAY_ZERO).days
    return f'<c r="{reference}" s="{CELL_STYLES[kind]}"><v>{value}</v></c>'


def _sheet_xml(columns, rows, is_first):
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"[:len(columns)]
    widths = "".join(
        f'<col min="{number}" max="{number}" width="{width}" customWidth="1"/>'
        for number, (_, _, width) in enumerate(columns, 1)
    )
    header = "".join(
        f'<c r="{letter}1" s="1" t="inlineStr"><is><t>{escape(title)}</t></is></c>'
        for letter, (title, _, _) in zip(letters, columns)
    )
    body = "".join(
        f'<row r="{number}">'
        + "".join(
            _cell(f"{letter}{number}", value, kind)
            for letter, value, (_, kind, _) in zip(letters, row, columns)
        )
        + "</row>"
        for number, row in enumerate(rows, 2)
    )
    return (
        f'{XML_HEAD}<worksheet xmlns="{MAIN_NS}"><sheetViews>'
        f'<sheetView tabSelected="{int(is_first)}" workbookViewId="0">'
        '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
        f'<cols>{widths}</cols><sheetData><row r="1">{header}</row>{body}</sheetData>'
        f'<autoFilter ref="A1:{letters[-1]}{len(rows) + 1}"/></worksheet>'
    )


def build_workbook(sheets):
    """Write (sheet name, columns, rows) items to an .xlsx file; a column is (title, kind, width)."""
    numbers = range(1, len(sheets) + 1)
    files = {
        "[Content_Types].xml": (
            f'{XML_HEAD}<Types xmlns="{PACKAGE_NS}/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            f'<Override PartName="/xl/workbook.xml" ContentType="{CONTENT_TYPE}.sheet.main+xml"/>'
            f'<Override PartName="/xl/styles.xml" ContentType="{CONTENT_TYPE}.styles+xml"/>'
            + "".join(
                f'<Override PartName="/xl/worksheets/sheet{n}.xml" ContentType="{CONTENT_TYPE}.worksheet+xml"/>'
                for n in numbers
            )
            + "</Types>"
        ),
        "_rels/.rels": (
            f'{XML_HEAD}<Relationships xmlns="{PACKAGE_NS}/relationships">'
            f'<Relationship Id="rId1" Type="{REL_NS}/officeDocument" Target="xl/workbook.xml"/></Relationships>'
        ),
        "xl/workbook.xml": (
            f'{XML_HEAD}<workbook xmlns="{MAIN_NS}" xmlns:r="{REL_NS}"><sheets>'
            + "".join(
                f'<sheet name={quoteattr(name)} sheetId="{n}" r:id="rId{n}"/>'
                for n, (name, _, _) in zip(numbers, sheets)
            )
            + "</sheets></workbook>"
        ),
        "xl/_rels/workbook.xml.rels": (
            f'{XML_HEAD}<Relationships xmlns="{PACKAGE_NS}/relationships">'
            + "".join(
                f'<Relationship Id="rId{n}" Type="{REL_NS}/worksheet" Target="worksheets/sheet{n}.xml"/>'
                for n in numbers
            )
            + f'<Relationship Id="rId{len(sheets) + 1}" Type="{REL_NS}/styles" Target="styles.xml"/></Relationships>'
        ),
        "xl/styles.xml": STYLES_XML,
    }
    for n, (_, columns, rows) in zip(numbers, sheets):
        files[f"xl/worksheets/sheet{n}.xml"] = _sheet_xml(columns, rows, n == 1)

    output = BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        for path, content in files.items():
            archive.writestr(path, content)
    output.seek(0)
    return output


MONTH = ("Month", "month", 18)
NAME = ("Name", "text", 24)
EMAIL = ("Email", "text", 32)


def special_workouts_sheets(connection, now, duration_minutes):
    popular, workouts, applicants = [], [], []
    for year in reversed(get_special_workout_years(connection, now.strftime("%Y"))):
        for item in get_special_workouts_report(connection, year)["months"]:
            if not item["workout_name"]:
                continue
            month = item["month"]
            popular.append((month, item["workout_name"], item["people"]))
            for workout in get_special_workouts_report(connection, year, month)["month_workouts"]:
                name = workout["workout_name"]
                workouts.append((month, name, workout["people"]))
                applicants.extend(
                    (month, name, person["name"], person["email"], person["times_in_year"])
                    for person in get_special_workouts_report(connection, year, month, name)["applicants"]
                )
    workout, users = ("Workout", "text", 22), ("Users applied", "number", 16)
    return [
        ("Most popular", (MONTH, workout, users), popular),
        ("All workouts", (MONTH, workout, users), workouts),
        ("Users", (MONTH, workout, NAME, EMAIL, ("Times applied in the year", "number", 27)), applicants),
    ]


def income_sheets(connection, now, duration_minutes):
    summary, buyers = [], []
    for month in reversed(get_income_months(connection, now.strftime("%Y-%m"))):
        report = get_income_report(connection, month)
        summary.append((month, *(item["total"] for item in report["types"]), report["total"]))
        for type_id, details in INCOME_TYPES.items():
            buyers.extend(
                (month, details["label"], buyer["name"], buyer["email"], buyer["purchases"], buyer["total"])
                for buyer in get_income_report(connection, month, type_id)["buyers"]
            )
    totals = [(details["label"], "money", 23) for details in INCOME_TYPES.values()]
    return [
        ("Income", (MONTH, *totals, ("Total", "money", 14)), summary),
        ("Users", (MONTH, ("Type", "text", 23), NAME, EMAIL, ("Purchases", "number", 13), ("Paid", "money", 13)),
         buyers),
    ]


def best_trainer_sheets(connection, now, duration_minutes):
    best, taught, types = [], [], []
    for month in reversed(get_taught_months(connection, now, duration_minutes)):
        report = get_best_trainer_report(connection, month, now, duration_minutes)
        best.extend((month, trainer["name"], trainer["workouts"]) for trainer in report["best"])
        for trainer in report["trainers"]:
            taught.append((
                month, trainer["name"], trainer["regular_workouts"], trainer["special_workouts"], trainer["workouts"],
            ))
            details = get_best_trainer_report(connection, month, now, duration_minutes, trainer["trainer_id"])
            types.extend(
                (month, trainer["name"], item["workout_type"], item["workouts"]) for item in details["workout_types"]
            )
    trainer, count = ("Trainer", "text", 24), ("Workouts taught", "number", 18)
    return [
        ("Best trainer", (MONTH, trainer, count), best),
        ("All trainers", (MONTH, trainer, ("Regular", "number", 12), ("Special", "number", 12),
                          ("Total", "number", 12)), taught),
        ("Workout types", (MONTH, trainer, ("Workout type", "text", 22), count), types),
    ]


def new_members_sheets(connection, now, duration_minutes):
    summary, members = [], []
    for year in reversed(get_new_member_years(connection, now.strftime("%Y"))):
        for item in get_new_members_report(connection, year)["months"]:
            if not item["members"]:
                continue
            month = item["month"]
            summary.append((month, item["members"], item["annual"], item["monthly"]))
            members.extend(
                (month, member["name"], member["email"], member["plan_name"], member["purchase_date"])
                for member in get_new_members_report(connection, year, month)["new_members"]
            )
    return [
        ("New members", (MONTH, ("New members", "number", 16), ("Annual", "number", 12), ("Monthly", "number", 12)),
         summary),
        ("Users", (MONTH, NAME, EMAIL, ("First membership", "text", 20), ("Bought on", "day", 14)), members),
    ]
