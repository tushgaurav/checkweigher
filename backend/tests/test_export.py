"""Excel export: the client's default layout and the changes made on the settings page."""

from __future__ import annotations

import io
from datetime import datetime

import pytest
from openpyxl import load_workbook
from pydantic import ValidationError
from test_db_integration import DAY, IST, db_url, run  # noqa: F401  (fixture)

from checkweigher.api import catalog, settings
from checkweigher.api.export import build_workbook
from checkweigher.api.filters import Filters
from checkweigher.api.schemas import ExportSettings, ProductInput, default_export_columns


def sheets(url: str) -> dict[str, list[tuple]]:
    wb = load_workbook(io.BytesIO(run(url, build_workbook, Filters(DAY, DAY, tz=IST), "Plant")))
    return {ws.title: list(ws.iter_rows(values_only=True)) for ws in wb}


def test_default_layout(db_url):  # noqa: F811
    async def list_product(conn):
        p = await catalog.save(conn, None, ProductInput(name="Rusk 500g", sku_name=" FM2112 ", line_sku="Line-1 5Kg.",
                                                        target_g=500))
        await conn.execute("UPDATE product_setting SET catalog_id = %s", (p.id,))
        return p

    product = run(db_url, list_product)
    assert (product.sku_name, product.line_sku) == ("FM2112", "Line-1 5Kg.")
    book = sheets(db_url)
    assert list(book) == ["CW-01", "CW-02", "Summary"]
    rows = book["CW-01"]
    assert set(rows[0]) == {None}
    assert rows[1] == (None, "Date and Time", "Date", "Shift", "Lower Limit(Gms.)", "Actual Weight(Gms.)",
                       "Upper Limit(Gms.)", "Status", "Giveaway(%)", "Operator 1", "Operator 2", "SKU Name", "Line SKU")
    assert rows[2] == (None, datetime(2026, 10, 5, 7, 0), datetime(2026, 10, 5), "A", 497, 501, 506, "PASS", 0.2, 0, 0,
                       "FM2112", "Line-1 5Kg.")
    assert rows[5][7:9] == ("FAIL", 1.5)
    assert rows[6][5:9] == (None, 506, "FAIL", None)  # detect two: no weight
    # 02:00 on the 6th still belongs to the night shift of the 5th
    assert rows[8][1:4] == (datetime(2026, 10, 6, 2, 0), datetime(2026, 10, 5), "C")
    assert len(rows) == 2 + 7

    # Without a SKU name the product name is printed.
    run(db_url, catalog.save, product.id, ProductInput(name="Rusk 500g", target_g=500))
    assert sheets(db_url)["CW-01"][2][11:] == ("Rusk 500g", None)


def test_changed_layout_and_reset(db_url):  # noqa: F811
    columns = {c.key: c for c in default_export_columns()}
    picked = [columns[k].model_copy(update={"show": True, "header": h}) for k, h in
              [("judgement", "Reason"), ("status", "=Result"), ("operator_1", "Op"), ("operator_2", "Op 2"),
               ("machine", "Line"), ("time", "Time")]]
    s = ExportSettings(columns=picked, pass_text="Good", fail_text="=Bad", operator_1="007", operator_2="",
                       blank_margin=False, summary_sheet=False)
    assert len(s.columns) == len(columns) and sum(c.show for c in s.columns) == 6
    run(db_url, settings.save_export_settings, s)
    run(db_url, settings.save_export_settings, s)  # overwrite
    assert run(db_url, settings.export_settings) == s
    book = sheets(db_url)
    assert list(book) == ["CW-01", "CW-02"]
    assert book["CW-01"][0] == ("Reason", "=Result", "Op", "Op 2", "Line", "Time")
    assert book["CW-01"][1] == ("OK", "Good", "007", None, "CW-01", datetime(2026, 10, 5, 7, 0).time())
    assert book["CW-01"][4][:2] == ("HI", "=Bad")
    wb = load_workbook(io.BytesIO(run(db_url, build_workbook, Filters(DAY, DAY, tz=IST), "Plant")))
    assert wb["CW-01"]["B1"].data_type == wb["CW-01"]["B5"].data_type == "s"  # text, not a formula

    assert run(db_url, settings.reset_export_settings) == run(db_url, settings.export_settings) == ExportSettings()


@pytest.mark.parametrize("bad", [
    {"columns": []}, {"columns": [{"key": "date", "header": "Date", "show": False}]},
    {"columns": [{"key": "date", "header": "Date", "show": True}] * 2},
    {"columns": [{"key": "date", "header": " ", "show": True}]},
    {"columns": [{"key": "nope", "header": "x", "show": True}]}, {"pass_text": ""}, {"operator_1": "a\x01b"},
])
def test_invalid_settings_are_rejected(bad):
    with pytest.raises(ValidationError):
        ExportSettings.model_validate(bad)
