"""Running product of a machine whose product settings are not readable (used by the API and the collector)."""

from __future__ import annotations

from psycopg import AsyncConnection

_UPSERT = ("INSERT INTO product_setting (machine_id, group_no, product_no, target_g, hihi_g, hi_g, lo_g, lolo_g, "
           "catalog_id) {source} ON CONFLICT (machine_id, group_no, product_no, target_g, hihi_g, hi_g, lo_g, lolo_g, "
           "tare_g, ow_exception, reject_stage) DO UPDATE SET last_seen = now() RETURNING id")


async def run_product(conn: AsyncConnection, machine_id: int, product_id: int) -> None:
    """Point the machine at a listed product's current target / limits (one product_setting row per distinct set)."""
    upsert = _UPSERT.format(source="SELECT %(m)s, 0, id, target_g, hihi_g, hi_g, lo_g, lolo_g, id FROM product "
                                   "WHERE id = %(p)s")
    await conn.execute(f"WITH s AS ({upsert}) UPDATE machine SET selected_product_id = %(p)s, "
                       "selected_setting_id = s.id FROM s WHERE machine.id = %(m)s",
                       {"m": machine_id, "p": product_id})


async def run_unlisted(conn: AsyncConnection, machine_id: int, group_no: int, product_no: int) -> None:
    """Point the machine at a product known only by its number on the indicator."""
    upsert = _UPSERT.format(source="VALUES (%(m)s, %(g)s, %(n)s, NULL, NULL, NULL, NULL, NULL, NULL)")
    await conn.execute(f"WITH s AS ({upsert}) UPDATE machine SET selected_product_id = NULL, "
                       "selected_setting_id = s.id FROM s WHERE machine.id = %(m)s",
                       {"m": machine_id, "g": group_no, "n": product_no})
