"""Windows background service for a site PC (installed by ``install.cmd``).

``run`` keeps the portable PostgreSQL, the collector and the API running without any window: it starts them, restarts
whatever stops and writes their output to ``var/log``. The other commands are what the desktop and Start menu icons
call. Linux deployments use Docker Compose instead.
"""

from __future__ import annotations

import argparse
import asyncio
import ctypes
import json
import logging
import msvcrt
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from collections.abc import Callable
from logging.handlers import RotatingFileHandler
from pathlib import Path
from urllib.parse import urlsplit

from checkweigher.config import AppConfig, load_config

log = logging.getLogger("cw.service")

BACKEND = Path(__file__).resolve().parents[2]
STATE_DIR = BACKEND / "var" / "service"
LOG_DIR = BACKEND / "var" / "log"
PG_CTL = BACKEND.parent / ".devtools" / "pgsql" / "bin" / "pg_ctl.exe"
PG_DATA = BACKEND.parent / ".devtools" / "pgdata"
PG_LOG = BACKEND.parent / ".devtools" / "postgres.log"
PG_PORT = 5433  # scripts/dev-db.ps1
TASK_NAME = "Checkweigher Dashboard"  # scripts/windows/startup-task.ps1

CHILD_STOP_TIMEOUT_S = 15.0  # the collector may need 5 s to give up on the database and spool its last records
STOP_TIMEOUT_S = 60.0
START_TIMEOUT_S = 90.0


def stop_with_parent(stop: Callable[[], object]) -> None:
    """Call `stop` on the running event loop once stdin closes, i.e. when the service stops us or dies itself."""
    loop = asyncio.get_running_loop()

    def wait() -> None:
        while os.read(0, 1):
            pass
        loop.call_soon_threadsafe(stop)

    threading.Thread(target=wait, daemon=True).start()


# --- single instance -------------------------------------------------------------------------------------------------

class InstanceLock:
    """Held by the running service. Windows releases it when the process ends, however it ends."""

    def __init__(self, path: Path):
        self.path = path
        self._fd: int | None = None

    def acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError:
            os.close(fd)
            return False
        self._fd = fd
        return True

    def release(self) -> None:
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None


def wait_until(condition: Callable[[], bool], timeout_s: float, interval_s: float = 0.3) -> bool:
    deadline = time.monotonic() + timeout_s
    while not condition():
        if time.monotonic() >= deadline:
            return False
        time.sleep(interval_s)
    return True


def is_running() -> bool:
    lock = InstanceLock(STATE_DIR / "lock")
    if lock.acquire():
        lock.release()
        return False
    return True


# --- run -------------------------------------------------------------------------------------------------------------

def rotating_log(name: str) -> RotatingFileHandler:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    return RotatingFileHandler(LOG_DIR / f"{name}.log", maxBytes=5_000_000, backupCount=5, encoding="utf-8")


class Child:
    """One supervised process: restarted when it exits, with a growing delay while it keeps failing."""

    def __init__(self, name: str, args: list[str]):
        self.name = name
        self.args = args
        self.proc: subprocess.Popen[bytes] | None = None
        self.started = 0.0
        self.next_start = 0.0
        self.delay = 1.0
        self.out = logging.getLogger(f"cw.service.{name}")
        self.out.propagate = False
        self.out.setLevel(logging.INFO)
        self.out.addHandler(rotating_log(name))

    def _copy_output(self, proc: subprocess.Popen[bytes]) -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            self.out.info("%s", line.decode("utf-8", "replace").rstrip())

    def poll(self) -> None:
        now = time.monotonic()
        if self.proc is None:
            if now < self.next_start:
                return
            self.proc = subprocess.Popen(
                self.args, cwd=BACKEND, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NO_WINDOW,
                env={**os.environ, "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1"})
            self.started = now
            threading.Thread(target=self._copy_output, args=(self.proc,), daemon=True).start()
            log.info("%s started", self.name)
        elif (code := self.proc.poll()) is not None:
            self.delay = 1.0 if now - self.started > 60 else min(self.delay * 2, 30.0)
            log.error("%s stopped (exit code %s); starting it again in %.0f s, see %s.log",
                      self.name, code, self.delay, self.name)
            self.proc = None
            self.next_start = now + self.delay

    def request_stop(self) -> None:
        if self.proc is not None and self.proc.stdin is not None:
            self.proc.stdin.close()

    def wait_stopped(self, timeout_s: float) -> None:
        if self.proc is None:
            return
        try:
            self.proc.wait(timeout_s)
            log.info("%s stopped", self.name)
        except subprocess.TimeoutExpired:
            log.warning("%s did not stop in time; ending it", self.name)
            self.proc.kill()
        self.proc = None


def port_open(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=1):
            return True
    except OSError:
        return False


class Database:
    """Keeps the portable PostgreSQL running and the schema up to date. Any other database is only migrated."""

    def __init__(self, url: str):
        self.url = url
        parts = urlsplit(url)
        self.managed = (parts.hostname in ("localhost", "127.0.0.1") and parts.port == PG_PORT
                        and PG_CTL.exists() and (PG_DATA / "PG_VERSION").exists())
        self.started_here = False
        self.migrated = False
        self.next_check = 0.0

    def _pg_ctl(self, *args: str) -> bool:
        # No pipes: the server would inherit them and keep them open.
        r = subprocess.run([str(PG_CTL), "-D", str(PG_DATA), *args], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=subprocess.CREATE_NO_WINDOW, check=False)
        return r.returncode == 0

    def poll(self) -> None:
        now = time.monotonic()
        if now < self.next_check:
            return
        self.next_check = now + 10
        if self.managed and not port_open("127.0.0.1", PG_PORT):
            log.info("starting the database")
            if self._pg_ctl("-l", str(PG_LOG), "-w", "-t", "30", "start"):
                self.started_here = True
            else:
                log.error("the database did not start; see %s", PG_LOG)
                return
        if not self.migrated:
            from checkweigher.db.migrate import migrate

            try:
                applied = migrate(self.url)
            except Exception as e:
                log.error("database not ready (%s); trying again", e)
                return
            self.migrated = True
            log.info("database ready%s", f"; applied {', '.join(applied)}" if applied else "")

    def stop(self) -> None:
        if self.started_here:
            log.info("stopping the database")
            self._pg_ctl("-m", "fast", "-w", "stop")


def keep_awake() -> None:
    """No packs are recorded while the PC sleeps, so do not let it (the screen may still turn off)."""
    es_continuous, es_system_required = 0x80000000, 0x00000001
    ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint(es_continuous | es_system_required))


def run(cfg: AppConfig, config_path: Path) -> int:
    lock = InstanceLock(STATE_DIR / "lock")
    if not wait_until(lock.acquire, 3):  # retried: is_running() holds the lock for a moment
        print("already running")
        return 0
    stop_file = STATE_DIR / "stop"
    stop_file.unlink(missing_ok=True)
    handler = rotating_log("service")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[handler])
    log.info("service started with %s", config_path)
    keep_awake()

    python = str(Path(sys.executable).with_name("python.exe"))
    db = Database(cfg.database.url)
    children = [Child(name, [python, "-m", f"checkweigher.{name}", "--config", str(config_path), "--stop-with-parent"])
                for name in ("collector", "api")]
    try:
        while not stop_file.exists():
            # The collector starts even if the database did not: it spools to disk meanwhile.
            for part in (db, *children):
                try:
                    part.poll()
                except Exception:
                    log.exception("unexpected error; carrying on")
            time.sleep(0.5)
        log.info("stop requested")
    finally:
        for c in children:
            c.request_stop()
        for c in children:
            c.wait_stopped(CHILD_STOP_TIMEOUT_S)
        db.stop()
        log.info("service stopped")
        stop_file.unlink(missing_ok=True)
        lock.release()
    return 0


# --- commands --------------------------------------------------------------------------------------------------------

def start(config_path: Path) -> bool:
    if is_running():
        return True
    # Prefer the scheduled task: started from there, the service survives a log-off.
    task = subprocess.run(["schtasks", "/run", "/tn", TASK_NAME], capture_output=True,
                          creationflags=subprocess.CREATE_NO_WINDOW, check=False)
    if task.returncode == 0 and wait_until(is_running, 15):
        return True
    subprocess.Popen(
        [str(Path(sys.executable).with_name("pythonw.exe")), "-m", "checkweigher.service", "run",
         "--config", str(config_path)],
        cwd=BACKEND, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
    return wait_until(is_running, 15)


def stop() -> bool:
    if not is_running():
        return True
    (STATE_DIR / "stop").touch()
    return wait_until(lambda: not is_running(), STOP_TIMEOUT_S)


def dashboard_url(cfg: AppConfig) -> str:
    host = "localhost" if cfg.api.host in ("0.0.0.0", "127.0.0.1", "::") else cfg.api.host
    return f"http://{host}:{cfg.api.port}"


def is_ready(cfg: AppConfig) -> bool:
    url = dashboard_url(cfg).replace("localhost", "127.0.0.1")
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(f"{url}/api/health", timeout=3) as r:
            return json.load(r).get("ok") is True
    except (OSError, ValueError, AttributeError):
        return False


def say(text: str, error: bool = False) -> None:
    """A message box when started from an icon (pythonw has no console), plain output otherwise."""
    if sys.stdout is None:
        ctypes.windll.user32.MessageBoxW(None, text, TASK_NAME, 0x10 if error else 0x40)
    else:
        print(text, file=sys.stderr if error else sys.stdout)


def check(cfg: AppConfig) -> None:
    from serial.tools import list_ports

    ports = {p.device.upper() for p in list_ports.comports()}
    print(f"Plant: {cfg.plant.name}")
    for m in cfg.machines:
        print(f"{m.name}:")
        if m.uses_serial and m.serial:
            missing = m.serial.url.upper().startswith("COM") and m.serial.url.upper() not in ports
            print(f"  serial port {m.serial.url}, {m.serial.baudrate} baud"
                  + (f"   <-- NOT FOUND on this PC (found: {', '.join(sorted(ports)) or 'none'})" if missing else ""))
        if m.uses_modbus and m.modbus:
            print(f"  indicator at {m.modbus.host}:{m.modbus.port}")
    print(f"Dashboard: {dashboard_url(cfg)}")


def main() -> int:
    p = argparse.ArgumentParser(description="Checkweigher background service (Windows)")
    p.add_argument("command", choices=["run", "start", "stop", "restart", "open", "status", "check"])
    p.add_argument("--config", help="path to config.yaml (default: $CW_CONFIG)")
    args = p.parse_args()

    if args.command == "stop":
        ok = stop()
        say("Checkweigher is stopped. Packs are NOT being recorded until it is started again." if ok
            else f"Checkweigher did not stop. See {LOG_DIR}", error=not ok)
        return 0 if ok else 1

    # Never fall back to config.yaml: that is the simulator.
    name = args.config or os.environ.get("CW_CONFIG")
    path = Path(name).resolve() if name else None
    if path is None or not path.is_file():
        say(f"Settings file not found: {path}" if path else "No settings file given (--config).", error=True)
        return 2
    try:
        cfg = load_config(path)
        if not cfg.machines:
            raise ValueError("no machines configured")
    except Exception as e:
        say(f"The settings file has a mistake:\n{path}\n\n{e}", error=True)
        return 2

    if args.command == "run":
        return run(cfg, path)
    if args.command == "check":
        check(cfg)
        return 0
    if args.command == "status":
        running, ready = is_running(), is_ready(cfg)
        print(f"service {'running' if running else 'stopped'}, dashboard {'ready' if ready else 'not ready'}")
        return 0 if running and ready else 1

    if args.command == "restart" and not stop():
        say(f"Checkweigher did not stop. See {LOG_DIR}", error=True)
        return 1
    if not (start(path) and wait_until(lambda: is_ready(cfg), START_TIMEOUT_S)):
        say(f"Checkweigher did not start properly. The reason is in the log files:\n{LOG_DIR}", error=True)
        return 1
    if args.command == "open":
        webbrowser.open(dashboard_url(cfg))
    else:
        say(f"Checkweigher is running: {dashboard_url(cfg)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
