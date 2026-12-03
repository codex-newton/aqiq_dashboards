# Copyright (c) 2026, Aqiq Solutions Limited
# For license information, please see license.txt
#
# Excel download for the dashboard pages.
#
# The page sends what the user is already looking at (KPI tiles, tables and the
# data behind each chart) as sheets of rows; this builds a styled .xlsx from it.
# No data is read here, so nothing beyond the user's own dashboard view can leak.

import json
import re
from io import BytesIO

import frappe
from frappe import _
from frappe.utils import now_datetime

MAX_SHEETS = 60
MAX_ROWS = 5000
MAX_COLS = 60
NUMBER = re.compile(r"^[-−]?\d{1,3}(,\d{3})*(\.\d+)?$|^[-−]?\d+(\.\d+)?$")
CURRENCY_PREFIX = re.compile(r"^[A-Za-z]{1,4}\.?\s?(?=[-−]?\d)")
PERCENT = re.compile(r"^[-−]?\d+(\.\d+)?%$")
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")
BAD_SHEET_CHARS = re.compile(r"[\[\]:*?/\\]")


@frappe.whitelist()
def download_xlsx(title, sheets):
	from openpyxl import Workbook
	from openpyxl.styles import Alignment, Font, PatternFill
	from openpyxl.utils import get_column_letter

	sheets = json.loads(sheets) if isinstance(sheets, str) else sheets
	if not isinstance(sheets, list) or not sheets:
		frappe.throw(_("Nothing to download"))

	wb = Workbook()
	wb.remove(wb.active)
	used = set()
	head_font = Font(bold=True, color="FFFFFF")
	head_fill = PatternFill("solid", fgColor="1F3A68")
	title_font = Font(bold=True, size=14)

	for sheet in sheets[:MAX_SHEETS]:
		rows = [r[:MAX_COLS] for r in (sheet.get("rows") or [])[:MAX_ROWS] if isinstance(r, list)]
		if not rows:
			continue
		ws = wb.create_sheet(sheet_name(sheet.get("name"), used))
		header_row = 1
		if sheet.get("caption"):
			ws.append([clean(sheet["caption"])])
			ws.cell(row=1, column=1).font = title_font
			ws.append([])
			header_row = 3
		for row in rows:
			ws.append([cell_value(v) for v in row])
		for cell in ws[header_row]:
			if cell.value is not None:
				cell.font = head_font
				cell.fill = head_fill
				cell.alignment = Alignment(vertical="center")
		for row in ws.iter_rows():
			for cell in row:
				# never let exported text run as a formula in Excel
				if isinstance(cell.value, str) and cell.value.startswith(FORMULA_START):
					cell.data_type = "s"
				elif isinstance(cell.value, Percent):
					cell.value = float(cell.value)
					cell.number_format = "0.0%"
		ws.freeze_panes = ws.cell(row=header_row + 1, column=1)
		for i, col in enumerate(ws.iter_cols(min_row=header_row), start=1):
			width = max((len(str(c.value)) for c in col if c.value is not None), default=8)
			ws.column_dimensions[get_column_letter(i)].width = min(max(width + 2, 10), 60)

	if not wb.worksheets:
		frappe.throw(_("Nothing to download"))

	out = BytesIO()
	wb.save(out)
	stamp = now_datetime().strftime("%Y-%m-%d %H%M")
	frappe.response.filename = f"{file_name(title)} {stamp}.xlsx"
	frappe.response.filecontent = out.getvalue()
	frappe.response.type = "binary"


class Percent(float):
	"""A share parsed from '12.5%', written as a number with a percent format."""


def clean(v):
	return re.sub(r"\s+", " ", str(v)).strip()


def cell_value(v):
	"""Numbers stay numbers; '1,234', 'KES 1,234' and '12.5' become numbers, the rest text."""
	if v is None:
		return None
	if isinstance(v, bool):
		return str(v)
	if isinstance(v, (int, float)):
		return v
	text = clean(v)
	if not text:
		return None
	if PERCENT.match(text):
		return Percent(round(float(text.replace("−", "-")[:-1]) / 100, 6))
	candidate = CURRENCY_PREFIX.sub("", text).replace("−", "-")
	if NUMBER.match(candidate):
		number = float(candidate.replace(",", ""))
		return int(number) if number.is_integer() and "." not in candidate else number
	return text


def sheet_name(name, used):
	base = BAD_SHEET_CHARS.sub(" ", clean(name or "Sheet"))[:31].strip() or "Sheet"
	candidate, n = base, 2
	while candidate.lower() in used:
		suffix = f" ({n})"
		candidate = base[: 31 - len(suffix)] + suffix
		n += 1
	used.add(candidate.lower())
	return candidate


def file_name(title):
	return re.sub(r"\s+", " ", re.sub(r"[^\w\- ]+", " ", clean(title or "Dashboard"))).strip() or "Dashboard"
