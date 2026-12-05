"""Offline tests for staged mic device picking. Does not open a stream."""
import unittest
import mic_device_pick as m


def dev(index, name, inn=1, out=0):
    return {"index": index, "name": name, "maxInputChannels": inn, "maxOutputChannels": out}


# Tower-like list: MME mapper + Brio, plus a Realtek jack that could become default.
TOWER = [
    dev(0, "Microsoft Sound Mapper - Input", 2),
    dev(1, "Microphone (Brio 100)", 1),
    dev(2, "Microsoft Sound Mapper - Output", 0, 2),
    dev(3, "1 - BenQ EL2870U (AMD High Defi)", 0, 2),
    dev(12, "Microphone (Brio 100)", 2),  # WASAPI
    dev(15, "Microphone (Realtek HD Audio Mic input)", 2),
    dev(19, "Microphone (Brio 100)", 1),  # WDM-KS
]


class PickTests(unittest.TestCase):
    def test_prefers_brio_over_realtek_even_when_default_is_realtek(self):
        self.assertEqual(m.pick_input_device_index(TOWER, default_index=15, name_pref="Brio"), 1)

    def test_uses_default_when_default_is_already_a_name_hit(self):
        self.assertEqual(m.pick_input_device_index(TOWER, default_index=12, name_pref="Brio"), 12)

    def test_default_when_name_pref_disabled(self):
        self.assertEqual(m.pick_input_device_index(TOWER, default_index=15, name_pref=None), 15)
        self.assertEqual(m.pick_input_device_index(TOWER, default_index=15, name_pref=""), 15)

    def test_any_input_when_default_missing(self):
        self.assertEqual(m.pick_input_device_index(TOWER, default_index=99, name_pref=None), 0)

    def test_no_inputs(self):
        self.assertIsNone(m.pick_input_device_index([dev(3, "speakers", 0, 2)], default_index=3, name_pref="Brio"))

    def test_env_pref_parser(self):
        self.assertEqual(m._name_pref_from_env(None), None)
        self.assertEqual(m._name_pref_from_env("  "), None)
        self.assertEqual(m._name_pref_from_env("default"), None)
        self.assertEqual(m._name_pref_from_env("auto"), None)
        self.assertEqual(m._name_pref_from_env("0"), None)
        self.assertEqual(m._name_pref_from_env("Brio"), "Brio")
        self.assertEqual(m._name_pref_from_env("  USB  "), "USB")

    def test_stale_laptop_index_ignored_if_name_matches_another(self):
        # A remembered laptop index that no longer exists must not win over the name.
        self.assertEqual(m.pick_input_device_index(TOWER, default_index=7, name_pref="Brio"), 1)


if __name__ == "__main__":
    unittest.main()
