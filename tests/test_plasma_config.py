import importlib.util
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parent.parent / "kde-plasma-config.py"
spec = importlib.util.spec_from_file_location("plasma_config", SCRIPT)
assert spec is not None and spec.loader is not None
pc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pc)


class KeyCodeAndFormattingTests(unittest.TestCase):
    def test_key_codes(self):
        self.assertEqual(pc.key_meta(1), 0x10000031)
        self.assertEqual(pc.key_meta(8), 0x10000038)
        self.assertEqual(pc.key_meta_shifted_symbol(1), 0x10000021)
        self.assertEqual(pc.key_meta_shifted_symbol(2), 0x10000040)
        self.assertEqual(pc.key_meta_shifted_symbol(6), 0x1000005E)
        self.assertEqual(pc.key_legacy_shift_meta(2), 0x12000032)

    def test_format_shortcuts(self):
        self.assertEqual(pc.format_shortcuts([]), "none")
        self.assertEqual(pc.format_shortcuts([(pc.key_meta(2),)]), "Meta+2")
        self.assertEqual(
            pc.format_shortcuts([(pc.key_meta_shifted_symbol(2),)]),
            "Meta+Shift+2",
        )
        self.assertEqual(
            pc.format_shortcuts([(pc.key_legacy_shift_meta(2),)]),
            "Meta+Shift+2",
        )
        self.assertEqual(
            pc.format_shortcuts([(0x11000030,), (0x05000030,)]),
            "Meta+F1, Ctrl+F1",
        )
        self.assertEqual(
            pc.format_shortcuts([(0x17000015,)]),
            "Meta+Ctrl+Shift+Down",
        )


class ParseKeysTests(unittest.TestCase):
    def test_single_shortcut(self):
        output = '{"type":"a(ai)","data":[[[[268435505,0,0,0]]]]}'
        self.assertEqual(pc.parse_keys(output), [(268435505,)])

    def test_multiple_shortcuts(self):
        output = (
            '{"type":"a(ai)","data":[[[[285212720,0,0,0]],'
            '[[83886128,0,0,0]]]]}'
        )
        self.assertEqual(
            pc.parse_keys(output),
            [(285212720,), (83886128,)],
        )

    def test_unbound_and_cleared_actions(self):
        self.assertEqual(
            pc.parse_keys('{"type":"a(ai)","data":[[[[0,0,0,0]]]]}'), []
        )
        self.assertEqual(
            pc.parse_keys('{"type":"a(ai)","data":[[]]}'), []
        )

    def test_multi_chord_shortcut(self):
        output = '{"type":"a(ai)","data":[[[[285212720,83886128,0,0]]]]}'
        self.assertEqual(
            pc.parse_keys(output), [(285212720, 83886128)]
        )

    def test_invalid_reply(self):
        with self.assertRaises(RuntimeError):
            pc.parse_keys("not json")
        with self.assertRaises(RuntimeError):
            pc.parse_keys('{"data": [[[["bad"]]]]}')


class ConfigurationTests(unittest.TestCase):
    def test_affected_actions_order_and_uniqueness(self):
        actions = list(pc.affected_actions())
        components = [component for component, _ in actions]
        first_task_manager = components.index("plasmashell")
        self.assertTrue(
            all(c == "kwin" for c in components[:first_task_manager])
        )
        self.assertEqual(len(actions), len(set(actions)))
        self.assertEqual(components.count("plasmashell"), 9)
        self.assertIn(("kwin", "Switch to Desktop 1"), actions)
        self.assertIn(("kwin", "Window to Desktop 8"), actions)

    def test_default_configuration_is_valid(self):
        pc.validate_configuration()

    def test_invalid_desktop_count(self):
        with patch.object(pc, "DESKTOP_COUNT", 10):
            with self.assertRaises(RuntimeError):
                pc.validate_configuration()
        with patch.object(pc, "TASK_MANAGER_SLOTS", 5):
            with self.assertRaises(RuntimeError):
                pc.validate_configuration()
        with patch.object(
            pc,
            "SHIFTED_DIGITS",
            {key: value for key, value in pc.SHIFTED_DIGITS.items() if key != 8},
        ):
            with self.assertRaises(RuntimeError):
                pc.validate_configuration()
        with patch.object(
            pc,
            "SHIFTED_DIGITS",
            {**pc.SHIFTED_DIGITS, 8: "**"},
        ):
            with self.assertRaises(RuntimeError):
                pc.validate_configuration()
        with patch.object(
            pc,
            "SHIFTED_DIGITS",
            {**pc.SHIFTED_DIGITS, 8: 42},
        ):
            with self.assertRaises(RuntimeError):
                pc.validate_configuration()


if __name__ == "__main__":
    unittest.main()
