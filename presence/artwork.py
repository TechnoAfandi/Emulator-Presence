"""Asynchronous game-cover lookup using MediaWiki's public search and image APIs."""
from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import queue
import re
import tempfile
import threading
import time
import unicodedata
from dataclasses import asdict, dataclass, replace
from difflib import SequenceMatcher
from pathlib import Path
from urllib.parse import quote, urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen

from PIL import Image

from .config import DATA_DIR


USER_AGENT = "EmulatorPresence/1.1 (Windows desktop game artwork lookup)"
FOUND_TTL = 30 * 24 * 60 * 60
MISS_TTL = 24 * 60 * 60
ERROR_TTL = 5 * 60
MAX_JSON = 1024 * 1024
MAX_IMAGE = 8 * 1024 * 1024


@dataclass(frozen=True)
class Artwork:
    status: str
    url: str = ""
    title: str = ""
    source_url: str = ""
    local_path: str = ""
    checked_at: float = 0


def normalize_title(value: str) -> str:
    value = re.sub(r"\s*\((?:\d{4}\s+)?(?:video\s+)?game\)\s*$", "", value, flags=re.I)
    value = unicodedata.normalize("NFKD", value.casefold().replace("™", "").replace("®", ""))
    value = "".join(char for char in value if not unicodedata.combining(char))
    value = value.replace("’", "").replace("'", "")
    return " ".join(re.findall(r"[^\W_]+", value, flags=re.UNICODE))


def match_score(game: str, title: str) -> float:
    query, candidate = normalize_title(game), normalize_title(title)
    if not query or not candidate:
        return 0
    if query == candidate:
        return 1
    # A strong fuzzy match must still preserve every sequel number and title word.
    if re.findall(r"\d+", query) != re.findall(r"\d+", candidate):
        return 0
    if set(query.split()) != set(candidate.split()):
        return 0
    score = SequenceMatcher(None, query, candidate).ratio()
    return score if score >= 0.90 else 0


def wikimedia_image_url(value: str) -> str:
    parsed = urlsplit(value)
    if parsed.scheme != "https" or parsed.hostname not in {"upload.wikimedia.org", "thumb.wikimedia.org"}:
        return ""
    if parsed.path.lower().endswith(".svg"):
        return ""
    # Tracking query parameters aren't needed to retrieve the image.
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", ""))


def choose_cover(game: str, pages: list[dict]) -> Artwork:
    candidates = []
    for page in pages:
        title = str(page.get("title", ""))
        description = str(page.get("description", "")).lower()
        if "game" not in description or re.search(r"\b(?:series|franchise|character|soundtrack|awards|film)\b", description):
            continue
        score = match_score(game, title)
        if not score:
            continue
        image = page.get("original") or {}
        image_url = wikimedia_image_url(str(image.get("source", "")))
        if not image_url:
            image_url = wikimedia_image_url(str((page.get("thumbnail") or {}).get("source", "")))
        if image_url:
            candidates.append((score, -int(page.get("index", 999)), title, image_url))
    if not candidates:
        return Artwork("not_found")
    _, _, title, image_url = max(candidates)
    return Artwork("found", url=image_url, title=title,
                   source_url="https://en.wikipedia.org/wiki/" + quote(title.replace(" ", "_")))


def request_bytes(url: str, maximum: int) -> bytes:
    request = Request(url, headers={"User-Agent": USER_AGENT})
    with urlopen(request, timeout=6) as response:
        data = response.read(maximum + 1)
    if len(data) > maximum:
        raise ValueError("Artwork response exceeded its size limit")
    return data


def search_cover(game: str) -> Artwork:
    parameters = {
        "action": "query", "format": "json", "formatversion": "2",
        "generator": "search", "gsrsearch": f"{game} video game", "gsrlimit": "8",
        "gsrnamespace": "0", "prop": "pageimages|description", "piprop": "original|thumbnail",
        "pithumbsize": "512", "pilicense": "any", "maxlag": "5",
    }
    data = json.loads(request_bytes("https://en.wikipedia.org/w/api.php?" + urlencode(parameters), MAX_JSON))
    if "error" in data:
        raise ValueError("Wikipedia could not complete the cover search")
    return choose_cover(game, data.get("query", {}).get("pages", []))


def download_cover(artwork: Artwork, directory: Path) -> Artwork:
    image_path = directory / (hashlib.sha256(artwork.url.encode()).hexdigest() + ".img")
    if not image_path.exists():
        data = request_bytes(artwork.url, MAX_IMAGE)
        with Image.open(io.BytesIO(data)) as image:
            if image.width * image.height > 20_000_000 or image.format not in {"JPEG", "PNG", "WEBP", "GIF", "AVIF"}:
                raise ValueError("Unsupported artwork image")
            image.verify()
        directory.mkdir(parents=True, exist_ok=True)
        image_path.write_bytes(data)
    return replace(artwork, local_path=str(image_path))


class ArtworkService:
    def __init__(self, on_change=lambda: None, *, directory: Path | None = None,
                 search=search_cover, download=download_cover, clock=time.time):
        self.directory = directory if directory is not None else DATA_DIR / "artwork"
        self.cache_path = self.directory / "cache.json"
        self.on_change, self.search, self.download, self.clock = on_change, search, download, clock
        self.lock = threading.Lock()
        self.tasks = queue.Queue()
        self.pending = set()
        self.cache: dict[str, Artwork] = {}
        self.worker = None
        self.stopped = False
        self._load()

    def _load(self):
        try:
            entries = json.loads(self.cache_path.read_text(encoding="utf-8"))
            for key, entry in entries.items():
                result = Artwork(**entry)
                if result.status not in {"found", "not_found", "unavailable"}:
                    continue
                if result.url and not wikimedia_image_url(result.url):
                    continue
                if result.local_path:
                    path = Path(result.local_path).resolve()
                    if path.parent != self.directory.resolve() or not path.exists():
                        result = replace(result, local_path="")
                result = replace(result, checked_at=float(result.checked_at))
                self.cache[key] = result
        except (OSError, ValueError, TypeError, AttributeError):
            self.cache = {}

    def _save(self):
        self.directory.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix="cache-", suffix=".tmp", dir=self.directory)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                json.dump({key: asdict(value) for key, value in self.cache.items()}, file, ensure_ascii=False, indent=2)
            os.replace(temporary, self.cache_path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def resolve(self, game: str) -> Artwork:
        key = normalize_title(game)
        if key in {"", "emulator running", "game title"} or re.fullmatch(r"(?:ppsa|cusa)\d+", key):
            return Artwork("idle")
        with self.lock:
            cached = self.cache.get(key)
            ttl = FOUND_TTL if cached and cached.status == "found" else (MISS_TTL if cached and cached.status == "not_found" else ERROR_TTL)
            if cached and self.clock() - cached.checked_at < ttl:
                return cached
            if key not in self.pending and not self.stopped:
                self.pending.add(key)
                if self.worker is None:
                    self.worker = threading.Thread(target=self._work, name="game-artwork", daemon=True)
                    self.worker.start()
                self.tasks.put((key, game[:200]))
            return cached if cached and cached.status == "found" else Artwork("searching")

    def refresh(self, game: str):
        with self.lock:
            self.cache.pop(normalize_title(game), None)
        self.on_change()

    def _work(self):
        while True:
            task = self.tasks.get()
            if task is None or self.stopped:
                return
            key, game = task
            try:
                result = self.search(game)
                if result.url:
                    try:
                        result = self.download(result, self.directory)
                    except (OSError, ValueError) as exc:
                        # Discord can still fetch the remote image if the local preview fails.
                        logging.info("Cover preview unavailable: %s", exc)
                result = replace(result, checked_at=self.clock())
                logging.info("Game artwork: %s / %s / %s", game, result.status, result.title)
            except Exception as exc:
                logging.info("Cover search unavailable: %s", exc)
                with self.lock:
                    previous = self.cache.get(key)
                result = replace(previous, checked_at=self.clock()) if previous and previous.url else Artwork("unavailable", checked_at=self.clock())
            with self.lock:
                self.cache[key] = result
                self.pending.discard(key)
                try:
                    self._save()
                except OSError:
                    logging.exception("Could not save artwork cache")
            self.on_change()

    def close(self):
        with self.lock:
            self.stopped = True
        self.tasks.put(None)
