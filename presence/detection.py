from __future__ import annotations

import ctypes
import fnmatch
import ntpath
import os
import re
from ctypes import wintypes
from dataclasses import dataclass

import psutil

from .config import Profile, Settings


GAME_TITLE_ALIASES = {
    "dk bananza": "Donkey Kong Bananza",
    "the legend of zelda ocarina of time": "The Legend of Zelda: Ocarina of Time",
}


def is_build_metadata(part: str) -> bool:
    if re.fullmatch(r"(?:(?:version|ver\.?)\s+)?v?\d+(?:\.\d+)+(?:[-+][\w.-]+)?", part, re.I):
        return True
    if re.match(r"^(?:MSVC|GCC|Clang|MinGW)\b", part, re.I):
        return True
    if re.fullmatch(r"(?=[0-9a-f]*\d)[0-9a-f]{7,40}(?:[-_][\w.-]+)?", part, re.I):
        return True
    if re.fullmatch(r"(?:build|revision|rev|commit|git)\s*[:#-]?\s*(?:v?\d[\w.-]*|[0-9a-f]{7,40})", part, re.I):
        return True
    return bool(re.fullmatch(r"(?:Release|Debug|x86[_-]64|x64|x86|ARM64|(?:32|64)[ -]?bit)", part, re.I))


@dataclass(frozen=True)
class RunningApp:
    profile_id: str
    pid: int
    process_name: str
    created: float
    window_title: str = ""
    game: str = "Emulator running"
    foreground: bool = False


def window_titles() -> tuple[dict[int, str], int]:
    if os.name != "nt":
        return {}, 0
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetForegroundWindow.restype = wintypes.HWND
    titles: dict[int, str] = {}

    @callback_type
    def visit(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            length = user32.GetWindowTextLengthW(hwnd)
            if length:
                buffer = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buffer, length + 1)
                pid = wintypes.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if len(buffer.value) > len(titles.get(pid.value, "")):
                    titles[pid.value] = buffer.value
        return True

    user32.EnumWindows(visit, 0)
    foreground = wintypes.DWORD()
    user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), ctypes.byref(foreground))
    return titles, foreground.value


def matches_name(process_name: str, profile: Profile) -> bool:
    return profile.enabled and any(
        fnmatch.fnmatchcase(process_name.casefold(), pattern.casefold()) for pattern in profile.processes
    )


def matches(process_name: str, profile: Profile, executable_path: str = "") -> bool:
    name_matches = matches_name(process_name, profile)
    if not name_matches or not profile.executable_paths:
        return name_matches
    if not executable_path:
        return False
    normalized = ntpath.normcase(ntpath.normpath(executable_path))
    return any(normalized == ntpath.normcase(ntpath.normpath(path.strip())) for path in profile.executable_paths)


def select_profile(process_name: str, executable_path: str, profiles: list[Profile]) -> Profile | None:
    candidates = [profile for profile in profiles if matches(process_name, profile, executable_path)]
    # A build-specific path filter takes priority over a generic executable match.
    return min(candidates, key=lambda profile: not bool(profile.executable_paths), default=None)


def extract_game(title: str, profile: Profile, command_line: list[str] | None = None) -> str:
    if profile.game_override.strip():
        return profile.game_override.strip()
    if title and profile.title_pattern:
        match = re.search(profile.title_pattern, title)
        if match and match.group("game"):
            return match.group("game").strip()
    # Kyty: [Fork build ... | Release] ASTRO BOT, PPSA21567, 01.018.000 [GPU ...]
    clean = re.sub(r"^(?:\[[^\]]*\]\s*)+", "", title).strip()
    if re.search(r"\b(?:PPSA|CUSA)\d+\b", clean, re.I):
        clean = re.split(r",\s*(?:PPSA|CUSA)\d+\b", clean, maxsplit=1, flags=re.I)[0]
    else:
        # Qt builds can insert commit hashes and compiler versions before the game.
        parts = [part.strip() for part in clean.split("|")]
        app_names = [profile.name, *profile.name.split("/"), *[ntpath.splitext(p)[0] for p in profile.processes]]
        app_names += ["yuzu", "ryujinx", "citron", "sudachi", "suyu", "shadps4", "fritchii"]
        def is_emulator(part: str) -> bool:
            return any(re.match(rf"^{re.escape(name.strip())}(?:\b|[-_])", part, re.I) for name in app_names if name.strip())
        meaningful = [p for p in parts if p and not is_emulator(p)
                      and not is_build_metadata(p)
                      and not re.search(r"\b(?:FPS|Vulkan|OpenGL|NVIDIA|AMD|Direct3D)\b", p, re.I)
                      and not re.fullmatch(r"[\d.]+(?:\s*ms)?", p)]
        clean = meaningful[0] if meaningful else ""
        clean = re.sub(r"\s*[-–—]\s*(?:" + "|".join(re.escape(n.strip()) for n in app_names if n.strip()) + r")(?:\s.*)?$", "", clean, flags=re.I)
    clean = re.sub(r"\s*\[[^\]]*\]\s*$", "", clean).strip(" -|,\t")
    clean = re.sub(r"\s*\((?:32|64)[ -]?bit\)\s*$", "", clean, flags=re.I).strip()
    clean = GAME_TITLE_ALIASES.get(clean.casefold(), clean)
    if clean and not re.fullmatch(r"(?:Kyty(?:PS5)?(?: Emulator)?|.* Launcher)", clean, re.I):
        # A path used as a window title must never expose the user's directories.
        return ntpath.splitext(ntpath.basename(clean))[0] if re.match(r"^(?:[A-Za-z]:[\\/]|\\\\)", clean) else clean
    args = command_line or []
    for index, arg in enumerate(args):
        if index and (args[index - 1] in ("--game", "-g") or ntpath.splitext(arg)[1].lower() in {".nsp", ".xci", ".zar", ".iso", ".chd", ".rom"}):
            return ntpath.splitext(ntpath.basename(arg))[0]
    return "Emulator running"


def scan(settings: Settings) -> list[RunningApp]:
    titles, foreground = window_titles()
    found: list[RunningApp] = []
    for process in psutil.process_iter(["pid", "name", "create_time"]):
        try:
            info = process.info
            name = info["name"] or ""
            candidates = [profile for profile in settings.profiles if matches_name(name, profile)]
            if not candidates:
                continue
            executable_path = ""
            if any(profile.executable_paths for profile in candidates):
                try:
                    executable_path = process.exe()
                except (psutil.Error, OSError):
                    pass
            profile = select_profile(name, executable_path, candidates)
            if profile is None:
                continue
            title = titles.get(info["pid"], "")
            try:
                args = process.cmdline() if not title else []
            except (psutil.Error, OSError):
                args = []
            found.append(RunningApp(profile.id, info["pid"], name, info["create_time"] or 0,
                                    title, extract_game(title, profile, args), info["pid"] == foreground))
        except (psutil.Error, OSError):
            continue
    return found


def select_active(found: list[RunningApp], settings: Settings, previous: RunningApp | None) -> RunningApp | None:
    if settings.prefer_foreground:
        front = next((item for item in found if item.foreground), None)
        if front:
            return front
        if previous:
            current = next((item for item in found if (item.profile_id, item.pid, item.created) ==
                            (previous.profile_id, previous.pid, previous.created)), None)
            if current:
                return current
    order = {profile.id: index for index, profile in enumerate(settings.profiles)}
    return min(found, key=lambda item: (order[item.profile_id], -bool(item.window_title), -item.created), default=None)


def available_processes() -> list[tuple[str, str]]:
    titles, _ = window_titles()
    result = set()
    for process in psutil.process_iter(["pid", "name"]):
        try:
            if process.info["pid"] in titles and process.info["name"]:
                result.add((process.info["name"], titles[process.info["pid"]]))
        except psutil.Error:
            continue
    return sorted(result, key=lambda pair: pair[0].casefold())
