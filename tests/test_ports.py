import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from presence.config import Profile, Settings, load_settings, save_settings, validate
from presence.detection import RunningApp, extract_game, matches, scan, select_profile
from presence.engine import build_activity


GAME = "The Legend of Zelda: Ocarina of Time"
FRITCHII_PATH = r"J:\Switch 2 Games\EMUs\zelda oot\Fritchii-v5.6\lichii.exe"


class PortProfileTests(unittest.TestCase):
    def setUp(self):
        self.hookshot = Profile(id="hookshot-oot", name="Hookshot (Ocarina of Time)", processes=["hookshot.exe"],
                                executable_paths=[r"J:\ocarina port\hookshot.exe", r"J:\ocarina port\bin\hookshot.exe"],
                                display_name="{game}", game_override=GAME, details="PC port", state="Playing via Hookshot")
        self.fritchii = Profile(id="fritchii", name="Fritchii", processes=["lichii.exe"],
                               executable_paths=[FRITCHII_PATH], display_name="{game}", details="Playing via {app}", state="")

    def test_hookshot_matches_launcher_and_game_but_not_builder_or_other_ports(self):
        for path in self.hookshot.executable_paths:
            self.assertTrue(matches("hookshot.exe", self.hookshot, path))
        self.assertFalse(matches("HookshotBuilder.exe", self.hookshot, r"J:\ocarina port\HookshotBuilder.exe"))
        self.assertFalse(matches("hookshot.exe", self.hookshot, r"J:\Another Game\hookshot.exe"))
        self.assertFalse(matches("hookshot.exe", self.hookshot))

    def test_fritchii_path_wins_over_generic_lichii_and_normalizes_windows_paths(self):
        generic = Settings().profiles[2]
        selected = select_profile("LICHII.EXE", FRITCHII_PATH.replace("\\", "/").upper(), [generic, self.fritchii])
        self.assertIs(selected, self.fritchii)
        self.assertIs(select_profile("lichii.exe", r"J:\Other\lichii.exe", [generic, self.fritchii]), generic)
        self.assertIs(select_profile("lichii.exe", "", [generic, self.fritchii]), generic)
        self.fritchii.enabled = False
        self.assertIs(select_profile("lichii.exe", FRITCHII_PATH, [generic, self.fritchii]), generic)

    def test_hookshot_game_name_is_stable_across_build_and_fps_titles(self):
        for title in ("Hookshot", "Hookshot v2.1.0 | 60 FPS", "Hookshot | Loading shaders", ""):
            self.assertEqual(extract_game(title, self.hookshot), GAME)

    def test_fritchii_brand_is_not_mistaken_for_game(self):
        for profile in (self.fritchii, Settings().profiles[2]):
            self.assertEqual(extract_game(f"Fritchii | Build 5.6 | {GAME} (64-bit) | Vulkan", profile), GAME)
            self.assertEqual(extract_game("Fritchii", profile), "Emulator running")

    def test_actual_fritchii_title_skips_standalone_version(self):
        for version in ("v5.7", "v5.8", "5.7.1", "v6.0-rc1", "Version v5.7"):
            title = f"Fritchii | {version} | Clang 22.1.8 | The Legend of Zelda Ocarina of Time (64-bit) | Nvidia"
            with self.subTest(version=version):
                self.assertEqual(extract_game(title, self.fritchii), GAME)
                self.assertEqual(extract_game(f"Fritchii | {version} | Clang 22.1.8", self.fritchii), "Emulator running")

    def test_version_filter_keeps_real_game_titles(self):
        for game in ("V-Rally 4", "Version Zero", "F1 2026", "The Legend of Zelda: Tears of the Kingdom"):
            with self.subTest(game=game):
                self.assertEqual(extract_game(f"Fritchii | v5.7 | {game} (64-bit) | Nvidia", self.fritchii), game)

    def test_both_profiles_put_game_first_with_cover(self):
        for profile in (self.hookshot, self.fritchii):
            app = RunningApp(profile.id, 123, profile.processes[0], 100, game=GAME)
            cover = "https://upload.wikimedia.org/wikipedia/en/game-cover.jpg"
            activity = build_activity(profile, app, 100, cover)
            self.assertEqual(activity["name"], GAME)
            self.assertEqual(activity["assets"]["large_image"], cover)
            self.assertEqual(activity["assets"]["large_text"], GAME)

    def test_scan_selects_specific_build_even_when_generic_profile_is_first(self):
        generic = Settings().profiles[2]
        process = SimpleNamespace(info={"pid": 42, "name": "lichii.exe", "create_time": 100}, exe=lambda: FRITCHII_PATH)
        title = f"Fritchii | {GAME} (64-bit) | Vulkan"
        with patch("presence.detection.psutil.process_iter", return_value=[process]), patch(
            "presence.detection.window_titles", return_value=({42: title}, 42)
        ):
            found = scan(Settings(profiles=[generic, self.fritchii]))
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].profile_id, "fritchii")
        self.assertEqual(found[0].game, GAME)

    def test_path_filters_roundtrip_and_reject_relative_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            settings = Settings(profiles=[self.hookshot, self.fritchii])
            save_settings(settings, path)
            self.assertEqual(load_settings(path), settings)
        self.fritchii.executable_paths = ["lichii.exe"]
        with self.assertRaises(ValueError):
            validate(Settings(profiles=[self.fritchii]))
