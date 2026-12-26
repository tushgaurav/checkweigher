"""Product list + per-machine selection, through the API and the collector's store (throwaway database)."""

from __future__ import annotations

import asyncio

import psycopg
import pytest
from fastapi import HTTPException
from psycopg.rows import dict_row
from pydantic import ValidationError
from test_db_integration import DAY, IST, db_url  # noqa: F401  (fixture)

from checkweigher.api import catalog, data
from checkweigher.api.filters import Filters
from checkweigher.api.schemas import ProductInput
from checkweigher.collector.store import Store
from checkweigher.config import MachineConfig
from checkweigher.db.pool import open_pool


def in_db(url: str, scenario) -> None:
    async def go():
        pool = await open_pool(url)
        try:
            async with await psycopg.AsyncConnection.connect(url, autocommit=True, row_factory=dict_row) as conn:
                await scenario(conn, Store(pool))
        finally:
            await pool.close()

    asyncio.run(go(), loop_factory=asyncio.SelectorEventLoop)


def machine(mid: int, product_settings_address: int | None) -> MachineConfig:
    return MachineConfig.model_validate({
        "id": mid, "code": f"CW-0{mid}", "name": f"Machine {mid}", "mode": "serial+modbus", "serial": {"url": "COM1"},
        "modbus": {"host": "192.0.2.1", "product_settings_address": product_settings_address}})


def test_select_edit_and_remove(db_url):  # noqa: F811
    async def scenario(conn, store: Store):
        await store.sync_machines([machine(1, None), machine(2, 619)])
        biscuit = await catalog.save(conn, None, ProductInput(name=" Biscuit 150g ", target_g=150, hi_g=155, lo_g=148))
        assert biscuit.name == "Biscuit 150g"
        assert await store.selected_product(1) is None

        await catalog.select(conn, 1, biscuit.id)
        first = await store.selected_product(1)
        assert first is not None and (first.name, first.target_g) == ("Biscuit 150g", 150)
        await catalog.select(conn, 1, biscuit.id)
        assert await store.selected_product(1) == first  # same settings, same product_setting row

        # A weighing made now keeps its target after the product is edited; the new name applies to history too.
        await conn.execute(
            "INSERT INTO weighing (ts, machine_id, seq, judgement, weight_g, target_g, product_id, shift_date, "
            "shift_code, source) VALUES ('2026-10-08 07:00+05:30', 1, 1, 'OK', 151, %s, %s, '2026-10-08', 'A', "
            "'serial')", (first.target_g, first.product_id))
        await catalog.save(conn, biscuit.id, ProductInput(name="Biscuit", target_g=152))
        second = await store.selected_product(1)
        assert second is not None and second.product_id != first.product_id and second.target_g == 152
        day = DAY.replace(day=8)
        s = await data.summary(conn, Filters(day, day, tz=IST))
        assert [(p.name, p.target_g, p.hi_g) for p in s.products] == [("Biscuit", 150, 155)]
        assert s.overall.ega_pct == pytest.approx(1 / 150 * 100)
        assert (await data.histogram(conn, Filters(day, day, tz=IST))).product.name == "Biscuit"

        # The dashboard gets the running product with the live status.
        await store.upsert_status([dict.fromkeys(
            ("serial_state", "modbus_state", "last_line_at", "last_modbus_at", "last_ts", "last_weight_g",
             "last_judgement", "last_seq", "indicator_group_no", "indicator_product_no",
             "device_counters")) | {"machine_id": 1, "product_id": second.product_id}])
        status = (await data.statuses(conn))[0]
        assert status.product.name == "Biscuit" and status.selected_product_id == biscuit.id

        for call, code in [
            (catalog.save(conn, None, ProductInput(name="BISCUIT", target_g=1)), 409),  # duplicate name
            (catalog.save(conn, 9999, ProductInput(name="x", target_g=1)), 404),
            (catalog.select(conn, 2, biscuit.id), 409),  # product is read from the indicator
            (catalog.select(conn, 99, biscuit.id), 404),
            (catalog.select(conn, 1, 9999), 404),
            (catalog.remove(conn, biscuit.id), 409),  # still selected
        ]:
            with pytest.raises(HTTPException) as e:
                await call
            assert e.value.status_code == code

        await catalog.select(conn, 1, None)
        assert await store.selected_product(1) is None
        await catalog.remove(conn, biscuit.id)
        assert await catalog.products(conn) == []
        assert (await data.summary(conn, Filters(day, day, tz=IST))).products[0].name == "Biscuit"
        await catalog.save(conn, None, ProductInput(name="Biscuit", target_g=150))  # the name is free again

    in_db(db_url, scenario)


def test_follow_the_indicator(db_url):  # noqa: F811
    async def scenario(conn, store: Store):
        await store.sync_machines([machine(1, None)])
        await catalog.select(conn, 1, None)
        await store.follow_indicator(99, 1, 1)  # unknown machine: ignored

        await store.follow_indicator(1, 1, 2)
        unlisted = await store.selected_product(1)
        assert unlisted is not None and (unlisted.name, unlisted.target_g) == ("G1-P2", None)
        await store.follow_indicator(1, 1, 2)
        assert await store.selected_product(1) == unlisted

        # Adding the product to the list is enough; the next read picks it up.
        rusk = ProductInput(name="Rusk", target_g=200, indicator_group_no=1, indicator_product_no=2)
        khari = ProductInput(name="Khari", target_g=100, indicator_group_no=2, indicator_product_no=2)
        rusk_id = (await catalog.save(conn, None, rusk)).id
        khari_id = (await catalog.save(conn, None, khari)).id
        await store.follow_indicator(1, 1, 2)
        assert (await store.selected_product(1)).name == "Rusk"
        await store.follow_indicator(1, 2, 2)
        assert (await store.selected_product(1)).name == "Khari"

        with pytest.raises(HTTPException) as e:
            await catalog.save(conn, khari_id, khari.model_copy(update={"indicator_group_no": 1}))
        assert e.value.status_code == 409 and "group 1 / product 2" in e.value.detail
        # A number taken off a running product no longer matches it.
        await catalog.save(conn, khari_id, ProductInput(name="Khari", target_g=100))
        await store.follow_indicator(1, 2, 2)
        assert (await store.selected_product(1)).name == "G2-P2"
        for p in (rusk_id, khari_id):
            await catalog.remove(conn, p)

    in_db(db_url, scenario)


@pytest.mark.parametrize("bad", [{"indicator_group_no": 1}, {"indicator_group_no": 0, "indicator_product_no": 1},
                                 {"indicator_group_no": 1, "indicator_product_no": 101},
                                 {"name": "  "}, {"target_g": 0}, {"hi_g": 149}, {"lo_g": 148, "lolo_g": 149},
                                 {"target_g": float("nan")}])
def test_invalid_products_are_rejected(bad):
    with pytest.raises(ValidationError):
        ProductInput(**({"name": "Biscuit", "target_g": 150} | bad))
