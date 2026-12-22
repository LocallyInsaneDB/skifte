"""Checks of the parts that need no windows, screens or settings. Run: python -m unittest discover tests"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import skifte_core as core  # noqa: E402
import skifte_mouse as mouse  # noqa: E402
import skifte_pages as pages  # noqa: E402


def screen(rect, work=None):
    return core.Screen(r"\\.\DISPLAY1", "x", "Test", rect, work or rect, 96, True)


class Hotkeys(unittest.TestCase):
    def test_reads_modifiers_and_key(self):
        self.assertEqual(core.parse_hotkey("Ctrl+Alt+Space"), (core.MOD_CONTROL | core.MOD_ALT, 0x20))
        self.assertEqual(core.parse_hotkey("Shift+F5"), (core.MOD_SHIFT, 0x74))

    def test_needs_a_modifier_and_a_known_key(self):
        for text in ("", "Space", "Ctrl+Nonsense"):
            self.assertIsNone(core.parse_hotkey(text), text)


class Placement(unittest.TestCase):
    def test_fractions_round_trip(self):
        work = (1920, -240, 3120, 1632)
        frac = (0, 0.25, 0.5, 1)
        self.assertEqual(tuple(core.rect_frac(work, core.frac_rect(work, frac))), frac)

    def test_window_follows_a_moved_screen(self):
        old = {"rect": [0, 0, 1920, 1080], "work": [0, 0, 1920, 1040]}
        new = screen((1920, 0, 3840, 1080), (1920, 0, 3840, 1040))
        self.assertEqual(core.offset_rect((100, 100, 900, 700), old, new), (2020, 100, 2820, 700))

    def test_window_is_kept_inside_a_smaller_screen(self):
        old = {"rect": [0, 0, 3840, 2160], "work": [0, 0, 3840, 2100]}
        new = screen((0, 0, 1920, 1080), (0, 0, 1920, 1040))
        l, t, r, b = core.offset_rect((3000, 1500, 3800, 2100), old, new)
        self.assertEqual((r - l, b - t), (800, 600))
        self.assertLessEqual(r, 1920 + 24)
        self.assertLessEqual(b, 1040 + 24)


class Text(unittest.TestCase):
    def test_title_change(self):
        self.assertEqual(core.title_change("PC-1 - Remote - Connected", "PC-1 - Remote - Disconnected"),
                         "Connected → Disconnected")

    def test_word_filter(self):
        self.assertTrue(core.says_any("This is URGENT", "urgent, Anna"))
        self.assertFalse(core.says_any("Lunch?", "urgent, Anna"))
        self.assertTrue(core.says_any("anything", ""))


class Pages(unittest.TestCase):
    def test_addresses(self):
        self.assertEqual(pages.clean_url("example.com/x"), "https://example.com/x")
        self.assertEqual(pages.clean_url("just some words"), "")
        self.assertEqual(pages.site("https://www.example.com/a"), "example.com")
        self.assertTrue(pages.is_blank("edge://newtab"))


class Mouse(unittest.TestCase):
    def test_key_names(self):
        self.assertEqual(mouse.keys_of("Ctrl+Alt+Shift+PgUp"), ({"Ctrl", "Alt", "Shift"}, "PgUp"))


if __name__ == "__main__":
    unittest.main()
