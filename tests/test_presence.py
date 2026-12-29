import copy
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from presence.config import Profile, Settings, load_settings, save_settings, validate
from presence.detection import RunningApp, extract_game, matches, select_active
from presence.engine import PresenceEngine, build_activity
from presence.rpc import RPCError


class FakeClock:
    def __init__(self):
        self.now = 1000

    def time(self):
        return self.now

    def monotonic(self):
        return self.now


class FakeRPC:
    def __init__(self):
        self.connected = False
        self.application_id = ""
        self.application_name = ""
        self.writes = []
        self.fail = False
        self.connects = []

    def connect(self, app_id):
        self.connects.append(app_id)
        if self.fail:
            raise RPCError("Discord closed")
        self.connected = True
        self.application_id = app_id

    def poll(self):
        if self.fail:
            raise RPCError("Discord restarted")

    def set_activity(self, activity):
        self.writes.append(copy.deepcopy(activity))

    def close(self):
        self.connected = False
        self.application_id = ""


class DetectionTests(unittest.TestCase):
    def setUp(self):
        self.settings = Settings()
        self.profile = self.settings.profiles[0]

    def test_actual_kyty_title(self):
        title = "[Fork build biggsymobile-png/KytyPS5 b121c0e | Release] ASTRO BOT, PPSA21567, 01.018.000 [NVIDIA GeForce RTX]"
        self.assertEqual(extract_game(title, self.profile), "ASTRO BOT")

    def test_game_title_with_punctuation(self):
        self.assertEqual(extract_game("[Release] Ratchet & Clank: Rift Apart, PPSA12345, 01.0 [GPU]", self.profile),
                         "Ratchet & Clank: Rift Apart")

    def test_launcher_is_ignored_and_names_are_case_insensitive(self):
        self.assertTrue(matches("KYTY_EMULATOR.EXE", self.profile))
        self.assertFalse(matches("kyty_launcher.exe", self.profile))
        self.assertFalse(matches("not_kyty_emulator.exe", self.profile))

    def test_explicit_globs_and_disabled_profile(self):
        profile = Profile(processes=["eden-*.exe"])
        self.assertTrue(matches("eden-nightly.exe", profile))
        self.assertFalse(matches("eden.exe", profile))
        profile.enabled = False
        self.assertFalse(matches("eden-nightly.exe", profile))

    def test_qt_titles_and_fallback(self):
        profile = self.settings.profiles[1]
        self.assertEqual(extract_game("Eden 0.0.4 | Super Mario Odyssey | Vulkan | 60 FPS", profile), "Super Mario Odyssey")
        self.assertEqual(extract_game("Eden", profile), "Emulator running")
        self.assertEqual(extract_game("", profile, ["eden.exe", "C:/Private/Games/Mario.xci"]), "Mario")

    def test_paths_are_not_published(self):
        self.assertEqual(extract_game(r"C:\Users\Example\Private\Mario.xci", self.profile), "Mario")

    def test_actual_eglantine_title_skips_commit_and_compiler(self):
        for game in ("DK Bananza", "Donkey Kong Bananza"):
            title = f"Eglantine | d6efc8ef08-nx2 | MSVC 19.44.35229.0 | {game} (64-bit) | Nvidia"
            with self.subTest(game=game):
                self.assertEqual(extract_game(title, self.settings.profiles[1]), "Donkey Kong Bananza")

    def test_build_only_eglantine_window_is_not_a_game(self):
        for title in ("Eglantine | d6efc8ef08-nx2 | MSVC 19.44.35229.0 | Nvidia",
                      "Eglantine | Build 212 | Release | x64", "Eden | GCC 14.2.0 | Debug"):
            with self.subTest(title=title):
                self.assertEqual(extract_game(title, self.settings.profiles[1]), "Emulator running")

    def test_build_metadata_is_removed_for_other_games_and_profiles(self):
        title = "Eglantine | d6efc8ef08-nx2 | MSVC 19.44.35229.0 | Super Mario Odyssey (64-bit) | Nvidia"
        self.assertEqual(extract_game(title, self.settings.profiles[1]), "Super Mario Odyssey")
        title = "Lichii | Build 212 | Clang 18.1.0 | The Legend of Zelda: Tears of the Kingdom (64-bit) | Vulkan"
        self.assertEqual(extract_game(title, self.settings.profiles[2]), "The Legend of Zelda: Tears of the Kingdom")

    def test_custom_game_selection_still_takes_priority(self):
        profile = self.settings.profiles[1]
        title = "Eglantine | d6efc8ef08-nx2 | MSVC 19.44.35229.0 | DK Bananza (64-bit) | Nvidia"
        profile.title_pattern = r"(?P<game>DK Bananza)"
        self.assertEqual(extract_game(title, profile), "DK Bananza")
        profile.game_override = "My custom game"
        self.assertEqual(extract_game(title, profile), "My custom game")

    def test_custom_regex_and_override(self):
        profile = Profile(title_pattern=r"Playing: (?P<game>.+?) \[")
        self.assertEqual(extract_game("Playing: Game A [60 FPS]", profile), "Game A")
        profile.game_override = "Game B"
        self.assertEqual(extract_game("Playing: Game A [60 FPS]", profile), "Game B")

    def test_foreground_then_current_then_profile_order(self):
        a = RunningApp("kyty", 1, "kyty.exe", 100)
        b = RunningApp("eglantine", 2, "eden.exe", 200, foreground=True)
        self.assertEqual(select_active([a, b], self.settings, a), b)
        b = replace(b, foreground=False)
        self.assertEqual(select_active([a, b], self.settings, b), b)
        self.assertEqual(select_active([b, a], self.settings, None), a)
        self.settings.prefer_foreground = False
        self.assertEqual(select_active([b, a], self.settings, b), a)
        self.assertIsNone(select_active([], self.settings, a))


class ConfigTests(unittest.TestCase):
    def test_roundtrip_and_default_profiles(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            settings = load_settings(path)
            self.assertEqual(len(settings.profiles), 3)
            settings.profiles[0].game_override = "A game — 日本語"
            save_settings(settings, path)
            self.assertEqual(load_settings(path), settings)
            self.assertEqual(list(path.parent.glob("*.tmp")), [])

    def test_invalid_config_is_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            path.write_text('{"application_id": "not a token"}', encoding="utf-8")
            before = path.read_bytes()
            with self.assertRaises(ValueError):
                load_settings(path)
            self.assertEqual(path.read_bytes(), before)

    def test_bad_templates_ids_paths_and_regex_are_rejected(self):
        for field, value in (("details", "{game.__class__}"), ("details", "{unknown}"), ("details", "{game"),
                             ("details", "{game!r}"), ("application_id", "secret"),
                             ("title_pattern", "(unfinished"), ("title_pattern", "(missing_named_group)"),
                             ("processes", [r"C:\Games\emulator.exe"])):
            with self.subTest(field=field, value=value):
                settings = Settings()
                setattr(settings.profiles[0], field, value)
                with self.assertRaises(ValueError):
                    validate(settings)

    def test_empty_profile_list_is_supported(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            settings = Settings(profiles=[])
            save_settings(settings, path)
            self.assertEqual(load_settings(path).profiles, [])


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.settings = Settings(application_id="123456789012345678")
        for profile in self.settings.profiles:
            profile.auto_artwork = False
        self.apps = [RunningApp("kyty", 42, "kyty_emulator.exe", 900, game="ASTRO BOT")]
        self.rpc = FakeRPC()
        self.clock = FakeClock()
        self.engine = PresenceEngine(self.settings, scanner=lambda _: list(self.apps), rpc=self.rpc, clock=self.clock)

    def test_initial_publish_and_unchanged_activity_is_not_resent(self):
        self.assertEqual(self.engine.step().status, "Live on Discord")
        self.assertEqual(self.rpc.writes[0]["details"], "ASTRO BOT")
        self.assertEqual(self.rpc.writes[0]["name"], "Kyty")
        self.clock.now += 100
        self.apps[0] = replace(self.apps[0], window_title="Different FPS in title")
        self.engine.step()
        self.assertEqual(len(self.rpc.writes), 1)

    def test_missing_id_detects_without_connecting(self):
        self.settings.application_id = ""
        self.engine.update_settings(self.settings)
        snapshot = self.engine.step()
        self.assertEqual(snapshot.status, "Setup needed")
        self.assertEqual(snapshot.activity["details"], "ASTRO BOT")
        self.assertFalse(self.rpc.connects)

    def test_switch_is_throttled_and_resets_timer_on_new_game(self):
        self.engine.step()
        self.clock.now += 2
        self.apps[0] = replace(self.apps[0], game="Another game")
        self.assertEqual(self.engine.step().status, "Switching")
        self.clock.now += 14
        snapshot = self.engine.step()
        self.assertEqual(snapshot.status, "Live on Discord")
        self.assertEqual(self.rpc.writes[-1]["details"], "Another game")
        self.assertEqual(self.rpc.writes[-1]["timestamps"]["start"], 1002)

    def test_close_and_pause_clear_immediately(self):
        self.engine.step()
        self.clock.now += 1
        self.engine.set_paused(True)
        self.assertEqual(self.engine.step().status, "Paused")
        self.assertIsNone(self.rpc.writes[-1])
        self.assertFalse(self.rpc.connected)
        self.engine.set_paused(False)
        self.clock.now += 16
        self.engine.step()
        self.apps.clear()
        self.assertEqual(self.engine.step().status, "Watching")
        self.assertIsNone(self.rpc.writes[-1])

    def test_reconnect_after_discord_restart(self):
        self.engine.step()
        self.rpc.fail = True
        self.clock.now += 16
        self.assertEqual(self.engine.step().status, "Discord unavailable")
        self.rpc.fail = False
        self.clock.now += 5
        self.assertEqual(self.engine.step().status, "Live on Discord")
        self.assertEqual(len(self.rpc.connects), 2)

    def test_profile_id_override_changes_connection(self):
        self.engine.step()
        self.clock.now += 16
        self.settings.profiles[0].application_id = "223456789012345678"
        self.engine.update_settings(self.settings)
        self.engine.step()
        self.assertEqual(self.rpc.connects[-1], "223456789012345678")
        self.assertIsNone(self.rpc.writes[-2])

    def test_disable_profile_clears_activity(self):
        self.engine.step()
        self.settings.profiles[0].enabled = False
        self.engine.update_settings(self.settings)
        self.apps.clear()
        self.assertEqual(self.engine.step().status, "Watching")
        self.assertIsNone(self.rpc.writes[-1])

    def test_rendered_fields_are_bounded_and_unicode_is_kept(self):
        profile = Profile(name="日本語", details="{game}" * 60, large_image="cover", large_text="{app}")
        activity = build_activity(profile, self.apps[0], 900)
        self.assertEqual(len(activity["details"]), 128)
        self.assertEqual(activity["assets"]["large_text"], "日本語")


if __name__ == "__main__":
    unittest.main()
