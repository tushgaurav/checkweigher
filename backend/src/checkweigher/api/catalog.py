"""Product list kept in the dashboard and the product selected on each machine."""

from __future__ import annotations

from fastapi import HTTPException
from psycopg import AsyncConnection
from psycopg.errors import UniqueViolation

from checkweigher.api import schemas as S

COLS = "id, name, target_g, hihi_g, hi_g, lo_g, lolo_g"
NOT_FOUND = "product not found"


async def products(conn: AsyncConnection) -> list[S.CatalogProduct]:
    cur = await conn.execute(f"SELECT {COLS} FROM product WHERE active ORDER BY lower(name)")
    return [S.CatalogProduct(**r) for r in await cur.fetchall()]  # type: ignore[arg-type]


async def save(conn: AsyncConnection, product_id: int | None, p: S.ProductInput) -> S.CatalogProduct:
    params = p.model_dump() | {"id": product_id}
    if product_id is None:
        sql = ("INSERT INTO product (name, target_g, hihi_g, hi_g, lo_g, lolo_g) VALUES (%(name)s, %(target_g)s, "
               f"%(hihi_g)s, %(hi_g)s, %(lo_g)s, %(lolo_g)s) RETURNING {COLS}")
    else:
        sql = ("UPDATE product SET name = %(name)s, target_g = %(target_g)s, hihi_g = %(hihi_g)s, hi_g = %(hi_g)s, "
               "lo_g = %(lo_g)s, lolo_g = %(lolo_g)s, updated_at = now() WHERE id = %(id)s AND active "
               f"RETURNING {COLS}")
    try:
        async with conn.transaction():
            row = await (await conn.execute(sql, params)).fetchone()
            if row is None:
                raise HTTPException(404, NOT_FOUND)
            if product_id is not None:
                # Machines running this product continue with the new target / limits.
                cur = await conn.execute("SELECT id FROM machine WHERE selected_product_id = %s", (product_id,))
                for m in await cur.fetchall():
                    await _apply(conn, m["id"], product_id)  # type: ignore[call-overload]
    except UniqueViolation:
        raise HTTPException(409, f"a product named {p.name!r} already exists") from None
    return S.CatalogProduct(**row)  # type: ignore[arg-type]


async def remove(conn: AsyncConnection, product_id: int) -> None:
    """Take a product off the list; its past weighings keep their name."""
    async with conn.transaction():
        # Row lock: a concurrent select() waits, then finds the product inactive.
        cur = await conn.execute("SELECT 1 FROM product WHERE id = %s AND active FOR UPDATE", (product_id,))
        if await cur.fetchone() is None:
            raise HTTPException(404, NOT_FOUND)
        cur = await conn.execute("SELECT code FROM machine WHERE selected_product_id = %s ORDER BY id", (product_id,))
        if used := [r["code"] for r in await cur.fetchall()]:  # type: ignore[call-overload]
            raise HTTPException(409, f"product is selected on {', '.join(used)}; select another product there first")
        await conn.execute("UPDATE product SET active = false, updated_at = now() WHERE id = %s", (product_id,))


async def select(conn: AsyncConnection, machine_id: int, product_id: int | None) -> None:
    async with conn.transaction():
        cur = await conn.execute("SELECT manual_product FROM machine WHERE id = %s AND active", (machine_id,))
        machine = await cur.fetchone()
        if machine is None:
            raise HTTPException(404, "machine not found")
        if not machine["manual_product"]:  # type: ignore[call-overload]
            raise HTTPException(409, "this machine reads its product from the indicator")
        if product_id is None:
            await conn.execute("UPDATE machine SET selected_product_id = NULL, selected_setting_id = NULL "
                               "WHERE id = %s", (machine_id,))
            return
        cur = await conn.execute("SELECT 1 FROM product WHERE id = %s AND active FOR SHARE", (product_id,))
        if await cur.fetchone() is None:
            raise HTTPException(404, NOT_FOUND)
        await _apply(conn, machine_id, product_id)


async def _apply(conn: AsyncConnection, machine_id: int, product_id: int) -> None:
    """Point the machine at the product's current target / limits (one product_setting row per distinct set)."""
    await conn.execute(
        "WITH s AS (INSERT INTO product_setting (machine_id, group_no, product_no, target_g, hihi_g, hi_g, lo_g, "
        "lolo_g, catalog_id) SELECT %(m)s, 0, id, target_g, hihi_g, hi_g, lo_g, lolo_g, id FROM product "
        "WHERE id = %(p)s ON CONFLICT (machine_id, group_no, product_no, target_g, hihi_g, hi_g, lo_g, lolo_g, "
        "tare_g, ow_exception, reject_stage) DO UPDATE SET last_seen = now() RETURNING id) "
        "UPDATE machine SET selected_product_id = %(p)s, selected_setting_id = s.id FROM s WHERE machine.id = %(m)s",
        {"m": machine_id, "p": product_id})
