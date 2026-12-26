"""Product list kept in the dashboard and the product selected on each machine."""

from __future__ import annotations

from fastapi import HTTPException
from psycopg import AsyncConnection
from psycopg.errors import UniqueViolation

from checkweigher.api import schemas as S
from checkweigher.db.products import run_product

FIELDS = ("name", "sku_name", "line_sku", "target_g", "hihi_g", "hi_g", "lo_g", "lolo_g", "indicator_group_no",
          "indicator_product_no")
COLS = ", ".join(("id", *FIELDS))
NOT_FOUND = "product not found"


async def products(conn: AsyncConnection) -> list[S.CatalogProduct]:
    cur = await conn.execute(f"SELECT {COLS} FROM product WHERE active ORDER BY lower(name)")
    return [S.CatalogProduct(**r) for r in await cur.fetchall()]  # type: ignore[arg-type]


async def save(conn: AsyncConnection, product_id: int | None, p: S.ProductInput) -> S.CatalogProduct:
    params = p.model_dump() | {"id": product_id}
    if product_id is None:
        sql = (f"INSERT INTO product ({', '.join(FIELDS)}) VALUES ({', '.join(f'%({c})s' for c in FIELDS)}) "
               f"RETURNING {COLS}")
    else:
        sql = (f"UPDATE product SET {', '.join(f'{c} = %({c})s' for c in FIELDS)}, updated_at = now() "
               f"WHERE id = %(id)s AND active RETURNING {COLS}")
    try:
        async with conn.transaction():
            row = await (await conn.execute(sql, params)).fetchone()
            if row is None:
                raise HTTPException(404, NOT_FOUND)
            if product_id is not None:
                # Machines running this product continue with the new target / limits.
                cur = await conn.execute("SELECT id FROM machine WHERE selected_product_id = %s", (product_id,))
                for m in await cur.fetchall():
                    await run_product(conn, m["id"], product_id)  # type: ignore[call-overload]
    except UniqueViolation as e:
        if e.diag.constraint_name == "product_indicator_no_uq":
            raise HTTPException(409, f"group {p.indicator_group_no} / product {p.indicator_product_no} on the "
                                     "indicator already belongs to another product") from None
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
        await run_product(conn, machine_id, product_id)
