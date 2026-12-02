"""AP Mod Launcher 0.9.17 builder compatibility integrated in Studio 1.0."""
import os
import sys
import unittest

sys.path.insert(0, os.environ["LUKGG_EDITOR_SOURCE"])
from ap_modding import modbuild  # noqa: E402
from ap_modding.modbuild import ModBuilder  # noqa: E402

SPRING = {"springPower": 0.05, "damping": 0.1}  # real BoneSpring fields (modbuild.SPRING_FIELDS)


def builder(mod):
    b = ModBuilder.__new__(ModBuilder)  # physics_settings reads only the edit description
    b.mod = mod
    return b


class Upstream0917Physics(unittest.TestCase):
    def test_bust_zone_from_0917_edits_is_accepted(self):
        settings, shared = builder({"physics": {"chest": SPRING, "bust": SPRING, "butt": SPRING}}).physics_settings()
        self.assertFalse(shared)
        self.assertEqual(settings["bust"], SPRING)

    def test_unknown_groups_are_still_rejected(self):
        with self.assertRaisesRegex(ValueError, "unknown physics groups"):
            builder({"physics": {"chest": SPRING, "tail": SPRING}}).physics_settings()

    def test_format2_shared_block_still_drives_only_the_chest_component(self):
        settings, shared = builder({"physics": dict(SPRING)}).physics_settings()
        self.assertTrue(shared)
        self.assertEqual(settings["chest"], SPRING)  # apply_physics uses only "chest" when shared
        self.assertEqual(set(settings), set(modbuild.PHYSICS_GROUPS))

    def test_existing_format3_edits_are_unchanged(self):
        mod = {"physics": {"chest": SPRING, "butt": SPRING, "belly": SPRING, "thighs": SPRING}}
        settings, shared = builder(mod).physics_settings()
        self.assertEqual((settings, shared), (mod["physics"], False))


if __name__ == "__main__":
    unittest.main()
