"""Checkweigher-wise Excel export.

One sheet of individual weighings per machine, then a Summary sheet with the
dashboard KPIs. Columns, headers and fixed texts come from the settings page;
the defaults reproduce the client's table.
"""

from __future__ import annotations

import io
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from typing import Any

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter
from psycopg import AsyncConnection

from checkweigher.api import data
from checkweigher.api.filters import Filters
from checkweigher.api.schemas import ExportColumnKey, ExportSettings, KPIs, MachineRef, Summary
from checkweigher.api.settings import export_settings

KPI_ROWS: list[tuple[str, str, str]] = [
    ("Products judged", "total", "0"),
    ("Passed", "passed", "0"),
    ("Rejected", "rejected", "0"),
    ("Overweight", "overweight", "0"),
    ("Underweight", "underweight", "0"),
    ("Feeding errors (detect two + unsplit)", "feeding_errors", "0"),
    ("Metal detected", "metal", "0"),
    ("EGA %", "ega_pct", "0.000"),
    ("EGA g/pack", "ega_g_per_pack", "0.00"),
    ("Overweight %", "overweight_pct", "0.00"),
    ("Underweight %", "underweight_pct", "0.00"),
    ("Feeding error %", "feeding_error_pct", "0.00"),
    ("Quantity (kg)", "quantity_kg", "#,##0.000"),
    ("Passed quantity (kg)", "passed_kg", "#,##0.000"),
    ("Mean (g)", "mean_g", "0.00"),
    ("Median (g)", "median_g", "0.00"),
    ("Mode (g)", "mode_g", "0.00"),
    ("Standard deviation (g)", "sd_g", "0.000"),
    ("Min (g)", "min_g", "0.00"),
    ("Max (g)", "max_g", "0.00"),
]


def _bold(ws, value) -> WriteOnlyCell:
    c = WriteOnlyCell(ws, value=value)
    c.data_type = "s"
    c.font = Font(bold=True)
    return c


def _text(ws, value: str | None) -> WriteOnlyCell | str | None:
    """Text typed by users: never a formula, even when it starts with '='."""
    if value is None or not value.startswith("="):
        return value  # much faster than a cell object
    c = WriteOnlyCell(ws, value=value)
    c.data_type = "s"
    return c


def _number(value: Decimal | None) -> float | None:
    return None if value is None else float(value)


def _operator(ws, value: str) -> WriteOnlyCell | int | str | None:
    return int(value) if value.isdecimal() and str(int(value)) == value else _text(ws, value or None)


def _cells(ws, machine: MachineRef, f: Filters, s: ExportSettings) -> dict[ExportColumnKey, Callable[[dict], Any]]:
    """How each column is made from a row of the query in _weighing_sheet."""
    ts_cell = WriteOnlyCell(ws, value=datetime.min)
    ts_cell.number_format = "yyyy-mm-dd hh:mm:ss.000"

    def timestamp(r: dict) -> WriteOnlyCell:
        ts_cell.value = r["ts"].astimezone(f.tz).replace(tzinfo=None)  # each row is written before the next is made
        return ts_cell

    operator_1, operator_2 = _operator(ws, s.operator_1), _operator(ws, s.operator_2)
    passed, failed = _text(ws, s.pass_text), _text(ws, s.fail_text)
    return {
        "timestamp": timestamp,
        "date": lambda r: r["shift_date"],
        "time": lambda r: r["ts"].astimezone(f.tz).time().replace(microsecond=0),
        "shift": lambda r: r["shift_code"],
        "lower_limit": lambda r: _number(r["lo_g"]),
        "weight": lambda r: _number(r["weight_g"]),
        "upper_limit": lambda r: _number(r["hi_g"]),
        "target": lambda r: _number(r["target_g"]),
        "status": lambda r: passed if r["judgement"] == "OK" else failed,
        "judgement": lambda r: r["judgement"],
        "giveaway": lambda r: _number(r["giveaway_pct"]),
        "operator_1": lambda r: operator_1,
        "operator_2": lambda r: operator_2,
        "sku_name": lambda r: _text(ws, r["sku_name"] or r["product_name"]),
        "line_sku": lambda r: _text(ws, r["line_sku"]),
        "product": lambda r: _text(ws, r["product_name"]),
        "machine": lambda r: machine.code,
        "seq": lambda r: r["seq"],
    }


async def _weighing_sheet(conn: AsyncConnection, wb: Workbook, machine: MachineRef, f: Filters,
                          s: ExportSettings) -> None:
    ws = wb.create_sheet(machine.code[:31])
    columns = [c for c in s.columns if c.show]
    margin = [None] if s.blank_margin else []
    if margin:
        ws.column_dimensions["A"].width = 3
    for i, c in enumerate(columns, start=1 + len(margin)):
        ws.column_dimensions[get_column_letter(i)].width = max(len(c.header) + 3, 24 if c.key == "timestamp" else 12)
    ws.freeze_panes = "A3" if margin else "A2"
    if margin:
        ws.append([])
    ws.append(margin + [_bold(ws, c.header) for c in columns])

    all_cells = _cells(ws, machine, f, s)
    cells = [all_cells[c.key] for c in columns]
    where, params = f.where("w")
    async with conn.transaction(), conn.cursor(name=f"export_{machine.id}") as cur:
        await cur.execute(
            "SELECT w.ts, w.shift_date, w.shift_code, w.seq, w.judgement, w.weight_g, w.target_g, p.lo_g, p.hi_g, "
            "round((w.weight_g - w.target_g) / nullif(w.target_g, 0) * 100, 2) AS giveaway_pct, c.sku_name, "
            "c.line_sku, coalesce(c.name, 'G' || p.group_no || '-P' || p.product_no) AS product_name "
            "FROM weighing w LEFT JOIN product_setting p ON p.id = w.product_id "
            f"LEFT JOIN product c ON c.id = p.catalog_id WHERE {where} ORDER BY w.ts", params)
        async for r in cur:
            ws.append(margin + [cell(r) for cell in cells])  # type: ignore[arg-type]


def _summary_sheet(wb: Workbook, summary: Summary, f: Filters, plant_name: str) -> None:
    ws = wb.create_sheet("Summary")
    ws.append([_bold(ws, f"{plant_name} - Checkweigher report")])
    ws.append(["Production dates", f"{f.date_from:%d-%m-%Y} to {f.date_to:%d-%m-%Y}"])
    ws.append(["Shift", f.shift or "All"])
    ws.append(["Generated", datetime.now(f.tz).strftime("%d-%m-%Y %H:%M")])
    ws.append([])
    columns: list[tuple[str, KPIs]] = [("All selected", summary.overall)]
    columns += [(m.machine.code, m.kpis) for m in summary.machines]
    ws.append([_bold(ws, "KPI")] + [_bold(ws, name) for name, _ in columns])
    for label, key, fmt in KPI_ROWS:
        row: list = [label]
        for _, k in columns:
            c = WriteOnlyCell(ws, value=getattr(k, key))
            c.number_format = fmt
            row.append(c)
        ws.append(row)


async def build_workbook(conn: AsyncConnection, f: Filters, plant_name: str) -> bytes:
    settings = await export_settings(conn)
    machines = await data.machines(conn, f.machine_ids)
    wb = Workbook(write_only=True)
    for m in machines:
        await _weighing_sheet(conn, wb, m, replace(f, machine_ids=[m.id]), settings)
    if settings.summary_sheet or not machines:  # a workbook needs at least one sheet
        _summary_sheet(wb, await data.summary(conn, f), f, plant_name)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
