import asyncio
import time
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

from checkweigher.collector.machine import MachineWorker
from checkweigher.collector.models import ManualProduct
from checkweigher.config import MachineConfig
from checkweigher.device import registers as R


class FakeWriter:
    def __init__(self) -> None:
        self.records = []

    def put(self, rec) -> None:
        self.records.append(rec)


class FakeStore:
    def __init__(self) -> None:
        self.events: list[str] = []
        self.selected: ManualProduct | Exception | None = None
        self.followed: list[tuple[int, int]] = []

    async def follow_indicator(self, machine_id, group_no, product_no) -> None:
        self.followed.append((group_no, product_no))

    async def selected_product(self, machine_id):
        if isinstance(self.selected, Exception):
            raise self.selected
        return self.selected

    async def event(self, machine_id, kind, message, detail=None) -> None:
        self.events.append(kind)


def serial_worker() -> tuple[MachineWorker, FakeStore, FakeWriter]:
    cfg = MachineConfig.model_validate({"id": 1, "code": "CW-01", "name": "CW", "mode": "serial",
                                        "serial": {"url": "COM7"}})
    store, writer = FakeStore(), FakeWriter()
    return MachineWorker(cfg, store, writer, lambda ts: (date(2026, 11, 12), "A")), store, writer  # type: ignore[arg-type]


async def test_repeated_result_lines_are_stored_once():
    # Site 1, 2026-11-12: line #69 arrived ~588k times and each copy was stored as a new pack.
    w, store, writer = serial_worker()
    t0 = datetime(2026, 11, 12, 6, 29, 9, tzinfo=UTC)
    lines = ["00068,OK,ST,+0000156.0 g", *["00069,OK,ST,+0000156.4 g"] * 1000, "00070,HI,ST,+0000170.0 g"]
    for i, line in enumerate(lines):
        w._on_serial_line(line, t0 + timedelta(milliseconds=i))
    await asyncio.sleep(0)
    assert [r.seq for r in writer.records] == [68, 69, 70]
    assert store.events.count("seq_duplicate") == 1


async def test_unnumbered_feeding_errors_are_not_deduplicated():
    w, _, writer = serial_worker()
    t0 = datetime(2026, 11, 12, 6, 0, tzinfo=UTC)
    for i, line in enumerate(["00001,OK,ST,+0000156.0 g", "*****,TD,**,**********  ", "*****,TD,**,**********  ",
                              "00004,OK,ST,+0000156.2 g"]):
        w._on_serial_line(line, t0 + timedelta(seconds=i))
    await asyncio.sleep(0)
    assert [r.judgement for r in writer.records] == ["OK", "TD", "TD", "OK"]


async def test_weighings_get_the_product_selected_in_the_dashboard():
    w, store, writer = serial_worker()
    t0 = datetime(2026, 11, 12, 6, 0, tzinfo=UTC)
    w._context_deadline = time.monotonic() + 10  # as in run(): hold packs until the selection has been read
    w._on_serial_line("00001,OK,ST,+0000150.2 g", t0)
    assert writer.records == []
    store.selected = ManualProduct(7, "Biscuit", Decimal(150))
    await w._refresh_selection()
    w._on_serial_line("00002,OK,ST,+0000150.4 g", t0 + timedelta(seconds=1))
    store.selected = ManualProduct(8, "Rusk", Decimal(200))
    await w._refresh_selection()
    w._on_serial_line("00003,LO,ST,+0000150.6 g", t0 + timedelta(seconds=2))
    store.selected = None
    await w._refresh_selection()
    w._on_serial_line("00004,OK,ST,+0000150.8 g", t0 + timedelta(seconds=3))
    await asyncio.sleep(0)
    assert [(r.product_id, r.target_g) for r in writer.records] == [(7, 150), (7, 150), (8, 200), (None, None)]
    assert store.events.count("product") == 3


async def test_database_outage_keeps_the_last_product():
    w, store, _ = serial_worker()
    store.selected = ManualProduct(7, "Biscuit", Decimal(150))
    await w._refresh_selection()
    store.selected = OSError("database down")
    loop = asyncio.create_task(w._selection_loop())
    await asyncio.sleep(0.01)
    assert not loop.done() and w.ctx is not None and w.ctx.product_id == 7
    loop.cancel()


class FakeModbus:
    """Answers register reads with the given words, or with a Modbus exception response."""

    def __init__(self, words: list[int] | None):
        self.words, self.reads = words, []

    async def read_holding_registers(self, address, count, device_id):
        self.reads.append((address, count))
        return SimpleNamespace(isError=lambda: self.words is None, registers=self.words)


def following_worker() -> tuple[MachineWorker, FakeStore]:
    cfg = MachineConfig.model_validate({
        "id": 1, "code": "CW-01", "name": "CW", "mode": "serial+modbus", "serial": {"url": "COM1"},
        "modbus": {"host": "192.0.2.1", "summary_address": 216, "weighing_result_address": None,
                   "product_settings_address": None}})
    store = FakeStore()
    return MachineWorker(cfg, store, FakeWriter(), lambda ts: (date(2026, 12, 26), "A")), store  # type: ignore[arg-type]


async def test_product_number_is_read_from_the_indicator():
    # Site 1, 2026-12-26: HR 1..2 read 1, 1 with product 01-001 selected and 2, 1 with 01-002.
    w, store = following_worker()
    client = FakeModbus([2, 1])
    await w._read_context(client)  # type: ignore[arg-type]
    assert client.reads == [(R.offset(1), 2)] and store.followed == [(1, 2)]
    row = w.status_row()
    assert (row["indicator_group_no"], row["indicator_product_no"]) == (1, 2)


async def test_unusable_product_number_falls_back_to_the_dashboard():
    w, store = following_worker()
    for words in ([0, 0], [1, 11], None):
        w.indicator_product = (1, 2)
        await w._read_context(FakeModbus(words))  # type: ignore[arg-type]
        assert w.indicator_product is None  # and the Modbus session goes on: no exception
    assert store.followed == [] and not w._followed.is_set()


async def test_last_product_is_not_used_until_the_indicator_was_asked():
    w, store = following_worker()
    store.selected = ManualProduct(7, "Yesterday's product", Decimal(150))
    loop = asyncio.create_task(w._selection_loop())
    await asyncio.sleep(0.01)
    assert w.ctx is None
    store.selected = ManualProduct(8, "Rusk", Decimal(200))
    await w._read_context(FakeModbus([2, 1]))  # type: ignore[arg-type]
    await asyncio.sleep(0.01)
    assert w.ctx is not None and w.ctx.product_id == 8
    loop.cancel()
