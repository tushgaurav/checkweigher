"""Windows background service: supervision parts that need no database or indicator."""

from __future__ import annotations

import asyncio
import subprocess
import sys
import time

import pytest

pytest.importorskip("msvcrt", reason="Windows only")

from checkweigher import service
from checkweigher.collector.writer import WeighingWriter
from checkweigher.config import AppConfig


@pytest.fixture(autouse=True)
def dirs(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "STATE_DIR", tmp_path / "service")
    monkeypatch.setattr(service, "LOG_DIR", tmp_path / "log")
    monkeypatch.setattr(service, "BACKEND", tmp_path)


def test_only_one_instance_holds_the_lock():
    lock = service.InstanceLock(service.STATE_DIR / "lock")
    assert not service.is_running()
    assert lock.acquire()
    assert service.is_running()
    lock.release()
    assert not service.is_running()


def test_child_is_restarted_after_it_stops_and_its_output_is_logged():
    child = service.Child("t-restart", [sys.executable, "-c", "print('hello', flush=True)"])
    child.poll()
    assert child.proc is not None
    child.proc.wait(20)
    child.poll()  # notices the exit
    assert child.proc is None and child.next_start > time.monotonic()
    child.next_start = 0
    child.poll()
    assert child.proc is not None
    child.proc.wait(20)
    log = service.LOG_DIR / "t-restart.log"
    assert service.wait_until(lambda: log.read_text().split() == ["hello", "hello"], 5)
    for h in list(child.out.handlers):
        child.out.removeHandler(h)
        h.close()


CHILD = """
import asyncio
from checkweigher.service import stop_with_parent
async def main():
    done = asyncio.Event()
    stop_with_parent(done.set)
    print("up", flush=True)
    await done.wait()
    print("clean", flush=True)
asyncio.run(main(), loop_factory=asyncio.SelectorEventLoop)
"""


def test_child_stops_cleanly_when_the_parent_closes_stdin():
    p = subprocess.Popen([sys.executable, "-c", CHILD], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    assert p.stdout is not None and p.stdout.readline().strip() == "up"
    out, _ = p.communicate(timeout=20)
    assert (out.strip(), p.returncode) == ("clean", 0)


def test_missing_settings_file_is_refused_instead_of_running_the_simulator(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(sys, "argv", ["service", "run", "--config", str(tmp_path / "nope.yaml")])
    assert service.main() == 2
    monkeypatch.delenv("CW_CONFIG", raising=False)
    monkeypatch.setattr(sys, "argv", ["service", "run"])
    assert service.main() == 2
    assert "not found" in capsys.readouterr().err


@pytest.mark.parametrize(("host", "url"), [("0.0.0.0", "http://localhost:8000"), ("127.0.0.1", "http://localhost:8000"),
                                           ("192.168.3.5", "http://192.168.3.5:8000")])
def test_dashboard_url(host, url):
    assert service.dashboard_url(AppConfig.model_validate({"api": {"host": host}})) == url


async def test_records_being_batched_are_written_when_the_collector_stops(tmp_path, monkeypatch):
    stored = []

    async def insert(self, batch):
        stored.extend(batch)

    monkeypatch.setattr(WeighingWriter, "_insert", insert)
    writer = WeighingWriter(None, str(tmp_path), flush_interval_s=30)  # type: ignore[arg-type]
    task = asyncio.create_task(writer.run())
    writer.put("a")  # type: ignore[arg-type]
    writer.put("b")  # type: ignore[arg-type]
    await asyncio.sleep(0.05)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert stored == []
    await writer.drain()
    assert stored == ["a", "b"]
