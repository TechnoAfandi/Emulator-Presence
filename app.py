from __future__ import annotations

import argparse
import ctypes
import json
import logging
import logging.handlers
import os
import queue
import sys
from ctypes import wintypes
from dataclasses import asdict

from presence.config import CONFIG_PATH, DATA_DIR, load_settings


def configure_logging():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(DATA_DIR / "emulator-presence.log",
                                                   maxBytes=500_000, backupCount=2, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", handlers=[handler])


def single_instance():
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateEventW.restype = wintypes.HANDLE
    kernel.SetEvent.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    mutex = kernel.CreateMutexW(None, False, r"Local\EmulatorPresence.Desktop")
    if not mutex:
        raise ctypes.WinError(ctypes.get_last_error())
    already_running = ctypes.get_last_error() == 183
    event = kernel.CreateEventW(None, False, False, r"Local\EmulatorPresence.ShowWindow")
    if already_running:
        kernel.SetEvent(event)
        kernel.CloseHandle(event)
        kernel.CloseHandle(mutex)
        return None, None
    return mutex, event


def main():
    parser = argparse.ArgumentParser(description="Automatically show Windows emulator activity on Discord.")
    parser.add_argument("--minimized", action="store_true", help="Start in the notification tray")
    parser.add_argument("--diagnose", action="store_true", help="Print detection results without connecting to Discord")
    parser.add_argument("--headless", action="store_true", help="Run the monitor in this console")
    args = parser.parse_args()
    configure_logging()
    try:
        settings = load_settings()
    except (ValueError, OSError) as exc:
        if args.diagnose or args.headless:
            print(str(exc), file=sys.stderr)
        else:
            ctypes.windll.user32.MessageBoxW(None, str(exc), "Emulator Presence — settings error", 0x10)
        return 1
    if args.diagnose:
        from presence.detection import scan
        print(json.dumps({"config": str(CONFIG_PATH), "application_id_configured": bool(settings.application_id),
                          "detected": [asdict(item) for item in scan(settings)]}, indent=2, ensure_ascii=False))
        return 0
    if os.name != "nt":
        print("Emulator Presence is currently a Windows desktop tool.", file=sys.stderr)
        return 1
    mutex, event = single_instance()
    if mutex is None:
        return 0
    try:
        if args.headless:
            from presence.engine import PresenceEngine
            engine = PresenceEngine(settings)
            engine.start()
            try:
                while True:
                    try:
                        snapshot = engine.events.get(timeout=1)
                        print(f"{snapshot.status}: {snapshot.message}", flush=True)
                    except queue.Empty:
                        continue
            except KeyboardInterrupt:
                pass
            finally:
                engine.stop()
                engine.thread.join(timeout=10)
        else:
            from presence.ui import PresenceApp
            app = PresenceApp(settings, minimized=args.minimized, show_event=event)
            app.mainloop()
    except Exception as exc:
        logging.exception("Application failed")
        if args.headless:
            raise
        ctypes.windll.user32.MessageBoxW(None, f"{exc}\n\nSee the log in {DATA_DIR}", "Emulator Presence", 0x10)
        return 1
    finally:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle(event)
        kernel.CloseHandle(mutex)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
