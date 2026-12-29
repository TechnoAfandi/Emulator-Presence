from __future__ import annotations

import copy
import json
import ntpath
import os
import re
import string
import tempfile
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from uuid import uuid4


DATA_DIR = Path(os.environ.get("APPDATA", Path.home())) / "Emulator Presence"
CONFIG_PATH = DATA_DIR / "config.json"
TEMPLATE_FIELDS = {"app", "game", "process"}


@dataclass
class Profile:
    id: str = field(default_factory=lambda: uuid4().hex)
    name: str = "New emulator"
    processes: list[str] = field(default_factory=list)
    executable_paths: list[str] = field(default_factory=list)
    enabled: bool = True
    application_id: str = ""
    display_name: str = "{app}"
    details: str = "{game}"
    state: str = "Playing on {app}"
    game_override: str = ""
    title_pattern: str = ""
    large_image: str = ""
    large_text: str = "{app}"
    auto_artwork: bool = True
    show_elapsed: bool = True


def default_profiles() -> list[Profile]:
    return [
        Profile(id="kyty", name="Kyty", processes=["kyty_emulator.exe", "kyty.exe"]),
        Profile(id="eglantine", name="Eglantine / Eden", processes=[
            "eglantine.exe", "eglantine-qt.exe", "eden.exe", "eden-qt.exe", "edin.exe",
        ]),
        Profile(id="lichii", name="Lichii", processes=["lichii.exe", "lichi.exe", "litchi.exe"]),
    ]


@dataclass
class Settings:
    application_id: str = ""
    poll_seconds: float = 2.0
    prefer_foreground: bool = True
    minimize_to_tray: bool = True
    profiles: list[Profile] = field(default_factory=default_profiles)


def validate_application_id(value: str) -> None:
    if value and not re.fullmatch(r"[0-9]{17,20}", value):
        raise ValueError("Application ID must be 17–20 digits. Copy it from General Information, not Bot Token.")


def validate_template(template: str) -> None:
    try:
        for _, name, spec, conversion in string.Formatter().parse(template):
            if name is not None and (name not in TEMPLATE_FIELDS or spec or conversion):
                raise ValueError("Use only {app}, {game}, and {process} in text templates.")
    except (ValueError, KeyError) as exc:
        raise ValueError(f"Invalid text template: {exc}") from exc


def validate(settings: Settings) -> None:
    validate_application_id(settings.application_id)
    if isinstance(settings.poll_seconds, bool) or not isinstance(settings.poll_seconds, (int, float)) or not 1 <= settings.poll_seconds <= 60:
        raise ValueError("Scan interval must be between 1 and 60 seconds.")
    ids = set()
    for profile in settings.profiles:
        if not profile.id or profile.id in ids:
            raise ValueError("Each profile must have a unique ID.")
        ids.add(profile.id)
        if not profile.name.strip():
            raise ValueError("Give every profile a name.")
        if not isinstance(profile.processes, list) or not all(isinstance(p, str) and p.strip() for p in profile.processes):
            raise ValueError(f"{profile.name}: executable names must be a list of nonempty strings.")
        if any("/" in p or "\\" in p for p in profile.processes):
            raise ValueError("Use executable names such as kyty_emulator.exe, without a folder path.")
        if not isinstance(profile.executable_paths, list) or not all(
            isinstance(path, str) and path.strip() and ntpath.isabs(path.strip())
            for path in profile.executable_paths
        ):
            raise ValueError(f"{profile.name}: executable path filters must be full Windows paths.")
        validate_application_id(profile.application_id)
        if not isinstance(profile.auto_artwork, bool):
            raise ValueError("Automatic artwork must be true or false.")
        for template in (profile.display_name, profile.details, profile.state, profile.large_text):
            validate_template(template)
        if profile.title_pattern:
            try:
                pattern = re.compile(profile.title_pattern)
            except re.error as exc:
                raise ValueError(f"{profile.name}: invalid game-title expression: {exc}") from exc
            if "game" not in pattern.groupindex:
                raise ValueError("Game-title expression needs a named group: (?P<game>...)")


def load_settings(path: Path = CONFIG_PATH) -> Settings:
    if not path.exists():
        return Settings()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("The root must be a JSON object.")
        allowed = {f.name for f in fields(Settings)} - {"profiles"}
        settings = Settings(**{k: v for k, v in raw.items() if k in allowed})
        if "profiles" in raw:
            keys = {f.name for f in fields(Profile)}
            settings.profiles = [Profile(**{k: v for k, v in p.items() if k in keys}) for p in raw["profiles"]]
        validate(settings)
        return settings
    except (ValueError, TypeError, AttributeError, KeyError) as exc:
        raise ValueError(f"Could not load {path}: {exc}\nYour file has been kept unchanged.") from exc


def save_settings(settings: Settings, path: Path = CONFIG_PATH) -> None:
    validate(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix="config-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(asdict(settings), file, indent=2, ensure_ascii=False)
            file.write("\n")
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def clone(settings: Settings) -> Settings:
    return copy.deepcopy(settings)
