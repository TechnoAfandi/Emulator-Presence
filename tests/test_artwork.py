import json
import tempfile
import threading
import unittest
from dataclasses import asdict
from pathlib import Path

from presence.artwork import Artwork, ArtworkService, ERROR_TTL, FOUND_TTL, choose_cover, match_score, normalize_title
from presence.config import Settings, load_settings
from presence.detection import RunningApp
from presence.engine import PresenceEngine
from test_presence import FakeClock, FakeRPC


IMAGE_URL = "https://upload.wikimedia.org/wikipedia/en/a/a9/Astro_Bot_cover_art.jpg"


def wiki_page(title, description="2024 video game", index=1):
    return {"title": title, "description": description, "index": index,
            "original": {"source": IMAGE_URL + "?utm_source=example"}}


class MatchingTests(unittest.TestCase):
    def test_exact_game_wins_over_first_search_result_and_series(self):
        result = choose_cover("ASTRO BOT", [wiki_page("Astro Bot Rescue Mission", index=1),
                              wiki_page("Astro Bot (series)", "Video game series", 2), wiki_page("Astro Bot", index=3)])
        self.assertEqual(result.title, "Astro Bot")
        self.assertEqual(result.url, IMAGE_URL)

    def test_unicode_and_video_game_disambiguation(self):
        self.assertEqual(normalize_title("Pokémon™ Legends: Arceus"), "pokemon legends arceus")
        self.assertEqual(match_score("SUPER MARIO ODYSSEY", "Super Mario Odyssey (video game)"), 1)
        self.assertEqual(match_score("Doom", "Doom (1993 video game)"), 1)

    def test_sequels_franchises_and_unrelated_search_results_are_rejected(self):
        for query, candidate in [("Astro Bot", "Astro Bot Rescue Mission"), ("Mario Kart 8", "Mario Kart 9"),
                                 ("Zelda", "The Legend of Zelda: Breath of the Wild"), ("Doom", "Doom II")]:
            self.assertEqual(match_score(query, candidate), 0)
        self.assertEqual(choose_cover("Astro Bot", [wiki_page("Astro Bot", "Fictional character")]).status, "not_found")

    def test_untrusted_urls_and_svg_originals(self):
        page = wiki_page("Astro Bot")
        page["original"]["source"] = "file:///C:/private/photo.jpg"
        self.assertEqual(choose_cover("Astro Bot", [page]).status, "not_found")
        page["original"]["source"] = "https://upload.wikimedia.org/wikipedia/logo.svg"
        page["thumbnail"] = {"source": IMAGE_URL}
        self.assertEqual(choose_cover("Astro Bot", [page]).url, IMAGE_URL)

    def test_existing_profiles_gain_automatic_artwork_without_losing_id(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text(json.dumps({"application_id": "987654321098765432", "profiles": [
                {"id": "kyty", "name": "Kyty", "processes": ["kyty.exe"]}]}))
            settings = load_settings(path)
            self.assertTrue(settings.profiles[0].auto_artwork)
            self.assertEqual(settings.application_id, "987654321098765432")


class CacheTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.directory = Path(self.temporary.name)
        self.services = []
        self.calls = []
        self.now = 1000
        self.changed = threading.Event()

    def tearDown(self):
        for service in self.services:
            service.close()
            if service.worker:
                service.worker.join(timeout=2)
        self.temporary.cleanup()

    def make_service(self, search=None, download=None):
        def default_search(game):
            self.calls.append(game)
            return Artwork("found", url=IMAGE_URL, title="Astro Bot")
        service = ArtworkService(self.changed.set, directory=self.directory, search=search or default_search,
                                 download=download or (lambda cover, _: cover), clock=lambda: self.now)
        self.services.append(service)
        return service

    def wait(self):
        self.assertTrue(self.changed.wait(timeout=2), "Artwork worker failed to finish")
        self.changed.clear()

    def test_first_lookup_is_async_and_next_launch_uses_persistent_cache(self):
        service = self.make_service()
        self.assertEqual(service.resolve("ASTRO BOT").status, "searching")
        self.wait()
        self.assertEqual(service.resolve("Astro Bot").url, IMAGE_URL)
        self.assertEqual(self.calls, ["ASTRO BOT"])
        cached = self.make_service()
        self.assertEqual(cached.resolve("ASTRO BOT").url, IMAGE_URL)
        self.assertEqual(self.calls, ["ASTRO BOT"])

    def test_slow_search_does_not_block_scan_or_duplicate_pending_requests(self):
        release = threading.Event()
        def slow_search(game):
            self.calls.append(game)
            release.wait(timeout=2)
            return Artwork("found", url=IMAGE_URL)
        service = self.make_service(search=slow_search)
        try:
            for _ in range(10):
                self.assertEqual(service.resolve("ASTRO BOT").status, "searching")
        finally:
            release.set()
        self.wait()
        self.assertEqual(len(self.calls), 1)

    def test_no_match_and_errors_are_cached_with_retry(self):
        def offline(game):
            self.calls.append(game)
            raise OSError("Offline")
        service = self.make_service(search=offline)
        service.resolve("ASTRO BOT")
        self.wait()
        self.assertEqual(service.resolve("ASTRO BOT").status, "unavailable")
        self.assertEqual(len(self.calls), 1)
        self.now += ERROR_TTL + 1
        service.resolve("ASTRO BOT")
        self.wait()
        self.assertEqual(len(self.calls), 2)

    def test_expired_cover_stays_available_when_network_is_offline(self):
        service = self.make_service()
        service.resolve("ASTRO BOT")
        self.wait()
        self.now += FOUND_TTL + 1
        def offline(game):
            raise OSError("Offline")
        service.search = offline
        self.assertEqual(service.resolve("ASTRO BOT").url, IMAGE_URL)
        self.wait()
        self.assertEqual(service.resolve("ASTRO BOT").url, IMAGE_URL)

    def test_failed_preview_download_does_not_discard_remote_cover(self):
        def failed_download(cover, _):
            raise OSError("Image download failed")
        service = self.make_service(download=failed_download)
        service.resolve("ASTRO BOT")
        self.wait()
        self.assertEqual(service.resolve("ASTRO BOT").url, IMAGE_URL)

    def test_refresh_retries_and_placeholder_titles_never_search(self):
        service = self.make_service()
        for game in ("", "Game title", "Emulator running", "PPSA21567"):
            self.assertEqual(service.resolve(game).status, "idle")
        self.assertFalse(self.calls)
        service.resolve("ASTRO BOT")
        self.wait()
        service.refresh("ASTRO BOT")
        self.changed.clear()
        service.resolve("ASTRO BOT")
        self.wait()
        self.assertEqual(len(self.calls), 2)

    def test_invalid_cache_cannot_supply_an_arbitrary_local_image(self):
        outside = self.directory.parent / "private-file.img"
        self.directory.joinpath("cache.json").write_text(json.dumps({"astro bot": asdict(
            Artwork("found", url=IMAGE_URL, local_path=str(outside), checked_at=1000))}))
        service = self.make_service()
        self.assertEqual(service.resolve("ASTRO BOT").local_path, "")


class FakeArtwork:
    def __init__(self):
        self.result = Artwork("searching")
        self.requests = []

    def resolve(self, game):
        self.requests.append(game)
        return self.result


class ArtworkEngineTests(unittest.TestCase):
    def setUp(self):
        self.settings = Settings(application_id="123456789012345678")
        self.apps = [RunningApp("kyty", 42, "kyty_emulator.exe", 900, game="ASTRO BOT")]
        self.artwork, self.rpc, self.clock = FakeArtwork(), FakeRPC(), FakeClock()
        self.engine = PresenceEngine(self.settings, scanner=lambda _: self.apps, artwork=self.artwork, rpc=self.rpc, clock=self.clock)

    def test_cover_updates_without_resetting_playtime_and_respects_interval(self):
        self.engine.step()
        self.assertNotIn("assets", self.rpc.writes[-1])
        self.artwork.result = Artwork("found", url=IMAGE_URL)
        self.clock.now += 2
        self.assertEqual(self.engine.step().status, "Switching")
        self.clock.now += 14
        self.assertEqual(self.engine.step().status, "Live on Discord")
        self.assertEqual(self.rpc.writes[-1]["assets"], {"large_image": IMAGE_URL, "large_text": "ASTRO BOT"})
        self.assertEqual(self.rpc.writes[-1]["timestamps"]["start"], 900)

    def test_manual_image_has_priority_without_triggering_search(self):
        self.settings.profiles[0].large_image = "custom_asset"
        self.engine.update_settings(self.settings)
        self.engine.step()
        self.assertEqual(self.rpc.writes[-1]["assets"]["large_image"], "custom_asset")
        self.assertFalse(self.artwork.requests)

    def test_disabled_paused_and_missing_id_do_not_search(self):
        self.settings.profiles[0].auto_artwork = False
        self.engine.update_settings(self.settings)
        self.engine.step()
        self.assertFalse(self.artwork.requests)
        self.settings.profiles[0].auto_artwork = True
        self.engine.update_settings(self.settings)
        self.engine.set_paused(True)
        self.engine.step()
        self.assertFalse(self.artwork.requests)
        self.engine.set_paused(False)
        self.settings.application_id = ""
        self.engine.update_settings(self.settings)
        self.engine.step()
        self.assertFalse(self.artwork.requests)
