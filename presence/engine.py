from __future__ import annotations

import logging
import queue
import threading
import time
from dataclasses import dataclass, field

from .artwork import Artwork, ArtworkService
from .config import Profile, Settings, clone
from .detection import RunningApp, scan, select_active
from .rpc import DiscordIPC, RPCError


UPDATE_INTERVAL = 15.0


def render_text(template: str, profile: Profile, app: RunningApp) -> str:
    return template.format(app=profile.name, game=app.game, process=app.process_name).strip()[:128]


def build_activity(profile: Profile, app: RunningApp, started: int, artwork_url: str = "") -> dict:
    result: dict = {"type": 0}
    for key, template in (("name", profile.display_name), ("details", profile.details), ("state", profile.state)):
        text = render_text(template, profile, app)
        if text:
            result[key] = text
    if profile.show_elapsed:
        result["timestamps"] = {"start": started}
    image = profile.large_image or (artwork_url if profile.auto_artwork else "")
    if image:
        result["assets"] = {"large_image": image,
                            "large_text": render_text(profile.large_text if profile.large_image else "{game}", profile, app)}
    return result


@dataclass
class Snapshot:
    status: str = "Starting"
    message: str = "Looking for your emulators…"
    active: RunningApp | None = None
    found: list[RunningApp] = field(default_factory=list)
    activity: dict | None = None
    started: int = 0
    published_name: str = ""
    artwork: Artwork | None = None


class PresenceEngine:
    def __init__(self, settings: Settings, *, scanner=scan, rpc=None, clock=time, artwork=None):
        self.settings = clone(settings)
        self.lock = threading.Lock()
        self.events: queue.Queue[Snapshot] = queue.Queue(maxsize=4)
        self.stop_event = threading.Event()
        self.wake_event = threading.Event()
        self.artwork = artwork if artwork is not None else ArtworkService(self.wake_event.set)
        self.thread: threading.Thread | None = None
        self.paused = False
        self.scanner = scanner
        self.rpc = rpc if rpc is not None else DiscordIPC()
        self.clock = clock
        self.active: RunningApp | None = None
        self.session_key = None
        self.started = 0
        self.last_sent = None
        self.last_update = float("-inf")
        self.last_attempt = float("-inf")

    def start(self):
        self.thread = threading.Thread(target=self._run, name="presence-monitor", daemon=True)
        self.thread.start()

    def update_settings(self, settings: Settings):
        with self.lock:
            self.settings = clone(settings)
        self.wake_event.set()

    def set_paused(self, paused: bool):
        with self.lock:
            self.paused = paused
        self.wake_event.set()

    def stop(self):
        self.stop_event.set()
        self.wake_event.set()

    def _emit(self, snapshot: Snapshot):
        if self.events.full():
            try:
                self.events.get_nowait()
            except queue.Empty:
                pass
        self.events.put_nowait(snapshot)

    def _clear(self):
        try:
            if self.rpc.connected:
                self.rpc.set_activity(None)
        except (RPCError, OSError, ValueError):
            logging.warning("Discord disconnected while clearing presence")
        finally:
            self.rpc.close()
            self.last_sent = None

    def step(self) -> Snapshot:
        with self.lock:
            settings, paused = clone(self.settings), self.paused
        found = self.scanner(settings)
        active = select_active(found, settings, self.active)
        self.active = active
        snapshot = Snapshot(active=active, found=found)
        if active:
            profile = next(profile for profile in settings.profiles if profile.id == active.profile_id)
            key = (profile.id, active.pid, active.created, active.game)
            if key != self.session_key:
                previous = self.session_key
                same_process = previous and previous[:3] == key[:3]
                self.started = int(self.clock.time() if same_process else (active.created or self.clock.time()))
                self.session_key = key
            snapshot.started = self.started
            snapshot.activity = build_activity(profile, active, self.started)
        else:
            self.session_key = None
        if paused or active is None:
            if self.rpc.connected:
                self._clear()
            snapshot.status = "Paused" if paused else "Watching"
            snapshot.message = "Presence is cleared. Resume when you’re ready." if paused else "Open an enabled emulator. Your presence will follow automatically."
            return snapshot
        application_id = profile.application_id or settings.application_id
        if not application_id:
            if self.rpc.connected:
                self._clear()
            snapshot.status = "Setup needed"
            snapshot.message = f"{profile.name} detected. Add your Discord Application ID in Settings to go live."
            return snapshot
        if profile.large_image:
            snapshot.artwork = Artwork("manual", url=profile.large_image)
        elif profile.auto_artwork:
            snapshot.artwork = self.artwork.resolve(active.game)
            if snapshot.artwork.url:
                snapshot.activity = build_activity(profile, active, self.started, snapshot.artwork.url)
        else:
            snapshot.artwork = Artwork("disabled")
        now = self.clock.monotonic()
        try:
            if self.rpc.connected:
                self.rpc.poll()
            target = (application_id, snapshot.activity)
            if target != self.last_sent:
                if now - self.last_update < UPDATE_INTERVAL:
                    snapshot.status = "Switching"
                    snapshot.message = f"Updating in {max(1, int(UPDATE_INTERVAL - (now - self.last_update)))}s to keep Discord updates spaced out."
                    return snapshot
                if now - self.last_attempt < 5:
                    snapshot.status = "Reconnecting"
                    snapshot.message = "Waiting to retry Discord. Keep the desktop app open."
                    return snapshot
                self.last_attempt = now
                if not self.rpc.connected or self.rpc.application_id != application_id:
                    if self.rpc.connected:
                        self._clear()
                    self.rpc.connect(application_id)
                self.rpc.set_activity(snapshot.activity)
                self.last_sent = target
                self.last_update = now
                logging.info("Presence updated: %s / %s / artwork=%s", profile.name, active.game,
                             snapshot.activity.get("assets", {}).get("large_image", "none"))
            snapshot.status = "Live on Discord"
            snapshot.message = f"Following {profile.name}. Presence clears when the emulator closes."
            snapshot.published_name = self.rpc.application_name
        except (RPCError, OSError, ValueError) as exc:
            self.rpc.close()
            self.last_sent = None
            snapshot.status = "Discord unavailable"
            snapshot.message = str(exc)
            logging.warning("Discord: %s", exc)
        return snapshot

    def _run(self):
        try:
            while not self.stop_event.is_set():
                self.wake_event.clear()
                try:
                    self._emit(self.step())
                except Exception:
                    logging.exception("Monitor error")
                    self._emit(Snapshot(status="Monitor error", message="Could not scan apps. See the log in Settings; retrying automatically."))
                with self.lock:
                    delay = self.settings.poll_seconds
                self.wake_event.wait(delay)
        finally:
            self.artwork.close()
            try:
                self._clear()
            except Exception:
                logging.exception("Could not clear presence on exit")
