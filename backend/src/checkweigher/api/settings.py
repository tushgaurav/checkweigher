"""Settings changed from the dashboard (app_setting table)."""

from __future__ import annotations

from psycopg import AsyncConnection

from checkweigher.api.schemas import ExportSettings

EXPORT = "export"


async def export_settings(conn: AsyncConnection) -> ExportSettings:
    row = await (await conn.execute("SELECT value FROM app_setting WHERE key = %s", (EXPORT,))).fetchone()
    return ExportSettings.model_validate(row["value"]) if row else ExportSettings()  # type: ignore[call-overload]


async def save_export_settings(conn: AsyncConnection, s: ExportSettings) -> ExportSettings:
    await conn.execute("INSERT INTO app_setting (key, value) VALUES (%s, %s::jsonb) "
                       "ON CONFLICT (key) DO UPDATE SET value = excluded.value, updated_at = now()",
                       (EXPORT, s.model_dump_json()))
    return s


async def reset_export_settings(conn: AsyncConnection) -> ExportSettings:
    await conn.execute("DELETE FROM app_setting WHERE key = %s", (EXPORT,))
    return ExportSettings()
