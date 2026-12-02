"""Studio 1.5: outfit slots, several replacements per character, shared donors and conflicts.

The appearance fixtures are the verified 1.5 classification of the client tables (from the
1.5 classification audit): Tushan Xiaoyu 101010 has two gameplay outfits
(006 default, 018 wardrobe) and two pajamas (012 default, 011 extra); Pei 101008 one gameplay
outfit and two pajamas; Abby 107003 two gameplay outfits and one pajama; Shalle 109002 one of
each plus the donor-only variant 090. Builds with real game data run in the 1.5 QA harness."""
import copy
import json
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, os.environ["LUKGG_EDITOR_SOURCE"])
from ap_modding import selection, studio_appearance_runtime, studio_outfits, studio_slots as ss  # noqa: E402

P = "Assets/ResourcesAssets/Character/Prefab/"
APP = Path(__file__).resolve().parents[1] / "app"


def A(cid, name, stem, skin, kind):
    return {"id": cid, "name": name, "prefab": P + stem + ".prefab", "variant": stem, "skin": skin, "kind": kind,
            "outfit_name": kind, "body": skin[:2],
            "part_assets": {skin: f"Assets/ResourcesAssets/Character/Part/ast_1_{skin}_lod0.asset"}}


APPEARANCES = [
    A("101010", "Tushan Xiaoyu", "pre_1_07_101010", "07_cloth_006", "default"),
    A("101010", "Tushan Xiaoyu", "pre_1_07_101029", "07_cloth_018", "alternate"),
    A("101010", "Tushan Xiaoyu", "pre_1_07_101019_t1", "07_cloth_012", "dorm"),
    A("101010", "Tushan Xiaoyu", "pre_1_07_101019", "07_cloth_011", "dorm-special"),
    A("101008", "Pei", "pre_1_01_101008", "01_cloth_006", "default"),
    A("101008", "Pei", "pre_1_01_101020_t1", "01_cloth_023", "dorm"),
    A("101008", "Pei", "pre_1_01_101020", "01_cloth_022", "dorm-special"),
    A("107003", "Abby", "pre_1_02_107003", "02_cloth_001", "default"),
    A("107003", "Abby", "pre_1_02_107003_p1", "02_cloth_004", "alternate"),
    A("107003", "Abby", "pre_1_02_107005_t1", "02_cloth_003", "dorm"),
    A("104001", "Minamoto Chiyo", "pre_1_06_104001_p1", "06_cloth_012", "special"),
    A("109002", "Shalle", "pre_1_04_109002", "04_cloth_018", "default"),
    A("109002", "Shalle", "pre_1_04_109004_t1", "04_cloth_079", "dorm"),
    A("109002", "Shalle", "pre_1_04_109002_p1", "04_cloth_090", "special"),
]
BY = {(a["id"], a["skin"][-3:]): a for a in APPEARANCES}


def swap(cid, src, dst_id, dst):
    s, t = BY[(cid, src)], BY[(dst_id, dst)]
    out = {"id": cid, "name": s["name"], "source_prefab": s["prefab"], "target_prefab": t["prefab"],
           "source_skin": s["skin"], "target_skin": t["skin"], "source_variant": s["variant"], "target_variant": t["variant"],
           "mode": "outfit" if cid == dst_id else "character"}
    if cid != dst_id:
        out["target_id"] = dst_id
    return out


def swap_mod(choice):
    return {"format": 4, "kind": "character-swap" if choice.get("target_id") else "outfit-swap",
            "parts": [f"Assets/ResourcesAssets/Character/Part/ast_1_{choice['source_skin']}_lod0.asset"],
            "edits": [], "outfit_swaps": [choice]}


def edit_mod(skin):
    return {"format": 4, "parts": [f"Assets/ResourcesAssets/Character/Part/ast_1_{skin}_lod0.asset",
                                   "Assets/ResourcesAssets/Character/Part/ast_1_04_hair_031_lod0.asset"],
            "edits": [{"part": f"Assets/ResourcesAssets/Character/Part/ast_1_{skin}_lod0.asset"}]}


class Classification(unittest.TestCase):
    def test_variable_slot_counts_and_roles(self):
        slots = ss.slots(APPEARANCES)
        counts = {cid: (len(e["gameplay"]), len(e["dorm"]), len(e["donor"])) for cid, e in slots.items()}
        self.assertEqual(counts["101010"], (2, 2, 0))  # Tushan: 006/018 gameplay, 012/011 pajamas
        self.assertEqual(counts["101008"], (1, 2, 0))
        self.assertEqual(counts["107003"], (2, 1, 0))
        self.assertEqual(counts["109002"], (1, 1, 1))  # 090 is a donor-only variant
        tushan = slots["101010"]
        self.assertEqual([s["skin"][-3:] for s in tushan["gameplay"]], ["006", "018"])
        self.assertEqual([s["skin"][-3:] for s in tushan["dorm"]], ["012", "011"])
        self.assertEqual([s["default"] for s in tushan["dorm"]], [True, False])
        self.assertFalse(slots["109002"]["donor"][0]["selectable"])

    def test_slot_identity_is_character_and_prefab(self):
        self.assertEqual(ss.slot_key("101010", P + "pre_1_07_101019_t1.prefab"), "101010/pre_1_07_101019_t1")
        self.assertNotEqual(ss.slot_key("101010", P + "pre_1_07_101019.prefab"),
                            ss.slot_key("101010", P + "pre_1_07_101019_t1.prefab"))

    def test_precedence_default_gameplay_first(self):
        choices = [swap("101010", "011", "101010", "012"), swap("101010", "018", "101010", "006"),
                   swap("101010", "012", "101010", "011")]
        ordered = ss.precedence(APPEARANCES, choices)
        self.assertEqual([c["source_skin"][-3:] for c in ordered], ["018", "012", "011"])

    def test_edit_skins_are_exact(self):
        self.assertEqual(ss._edited_skins(edit_mod("04_cloth_090")), {"04_cloth_090"})
        self.assertEqual(ss._edited_skins({"parts": ["Assets/x/ast_1_04_cloth_0900_lod0.asset"]}), set())


class Conflicts(unittest.TestCase):
    def test_independent_slots_of_one_character_combine(self):
        choices = [swap("101010", "006", "101010", "018"), swap("101010", "012", "101010", "011"),
                   swap("101008", "023", "101008", "022")]
        self.assertEqual(ss.choice_conflicts(choices), [])

    def test_shared_donor_is_allowed(self):
        choices = [swap("109002", "018", "109002", "090"), swap("109002", "079", "109002", "090"),
                   swap("107003", "004", "104001", "012"), swap("107003", "001", "104001", "012")]
        self.assertEqual(ss.choice_conflicts(choices), [])

    def test_two_replacements_of_one_slot_are_refused(self):
        problems = ss.choice_conflicts([swap("109002", "018", "109002", "090"), swap("109002", "018", "109002", "079")])
        self.assertEqual(len(problems), 1)
        self.assertIn("109002/pre_1_04_109002 has 2 enabled replacements", problems[0])

    def test_chained_and_swapped_replacements_are_refused(self):
        chain = ss.choice_conflicts([swap("101010", "006", "101010", "018"), swap("101010", "018", "101010", "011")])
        self.assertTrue(any("Chained or swapped" in p for p in chain))
        both = ss.choice_conflicts([swap("101010", "006", "101010", "018"), swap("101010", "018", "101010", "006")])
        self.assertEqual(sum("Chained or swapped" in p for p in both), 2)


class Configurations(unittest.TestCase):
    def setUp(self):
        self.mods = {
            "shal_090": edit_mod("04_cloth_090"),
            "Shalle_outfit_018_to_090": swap_mod(swap("109002", "018", "109002", "090")),
            "Shalle_outfit_079_to_090": swap_mod(swap("109002", "079", "109002", "090")),
            "shal_018": edit_mod("04_cloth_018"),
            "Tushan_outfit_006_to_018": swap_mod(swap("101010", "006", "101010", "018")),
            "Tushan_outfit_012_to_011": swap_mod(swap("101010", "012", "101010", "011")),
        }

    def slot(self, report, key):
        return next(s for c in report["characters"] for g in ("gameplay", "dorm", "donor") for s in c[g] if s["slot"] == key)

    def test_effective_state_per_slot_and_shared_donor(self):
        on = {"shal_090", "Shalle_outfit_018_to_090", "Shalle_outfit_079_to_090",
              "Tushan_outfit_006_to_018", "Tushan_outfit_012_to_011"}
        report = ss.configurations(APPEARANCES, self.mods, on)
        self.assertEqual(report["conflicts"], [])
        self.assertEqual(self.slot(report, "109002/pre_1_04_109002")["effective"], "replacement")
        self.assertEqual(self.slot(report, "109002/pre_1_04_109004_t1")["effective"], "replacement")
        self.assertEqual(self.slot(report, "109002/pre_1_04_109002_p1")["effective"], "edit")
        rep = self.slot(report, "109002/pre_1_04_109002")["replacements"][0]
        self.assertEqual((rep["donorEdit"], rep["donorEditEnabled"]), ("shal_090", True))
        self.assertEqual(report["sharedDonors"], {"109002/pre_1_04_109002_p1":
                                                  ["109002/pre_1_04_109002", "109002/pre_1_04_109004_t1"]})
        self.assertEqual(self.slot(report, "101010/pre_1_07_101010")["effective"], "replacement")
        self.assertEqual(self.slot(report, "101010/pre_1_07_101019_t1")["effective"], "replacement")
        self.assertEqual(self.slot(report, "101010/pre_1_07_101029")["effective"], "original")

    def test_disabling_one_slot_leaves_the_others(self):
        on = {"shal_090", "Shalle_outfit_018_to_090", "Tushan_outfit_012_to_011"}
        report = ss.configurations(APPEARANCES, self.mods, on)
        self.assertEqual(self.slot(report, "109002/pre_1_04_109004_t1")["effective"], "original")
        self.assertFalse(self.slot(report, "109002/pre_1_04_109004_t1")["replacements"][0]["enabled"])  # kept, off
        self.assertEqual(self.slot(report, "109002/pre_1_04_109002")["effective"], "replacement")
        self.assertEqual(report["sharedDonors"], {})

    def test_edit_and_replacement_of_one_slot_conflict(self):
        report = ss.configurations(APPEARANCES, self.mods, {"shal_018", "Shalle_outfit_018_to_090"})
        self.assertEqual(self.slot(report, "109002/pre_1_04_109002")["effective"], "conflict")
        self.assertIn("hide the edit", report["conflicts"][0])
        # both kept in the library; only enabling both is refused
        self.assertEqual(ss.configurations(APPEARANCES, self.mods, {"shal_018"})["conflicts"], [])

    def test_replacement_with_disabled_donor_edit_shows_the_original_donor(self):
        report = ss.configurations(APPEARANCES, self.mods, {"Shalle_outfit_018_to_090"})
        rep = self.slot(report, "109002/pre_1_04_109002")["replacements"][0]
        self.assertEqual((rep["donorEdit"], rep["donorEditEnabled"]), ("shal_090", False))

    def test_report_is_deterministic_and_json(self):
        on = set(self.mods)
        first = json.dumps(ss.configurations(APPEARANCES, self.mods, on), sort_keys=True)
        again = json.dumps(ss.configurations(list(reversed(APPEARANCES)), dict(reversed(self.mods.items())), on), sort_keys=True)
        self.assertEqual(first, again)


class FakeObj:
    """An AssetBundle whose tree() re-reads the original bytes, like UnityPy's read_typetree()."""

    def __init__(self, name, container):
        self.sfile, self.saved = SimpleNamespace(name=name), []
        self._original = {"m_Container": container}
        self.reader = SimpleNamespace(path_id=1, save_typetree=lambda tree: self.saved.append(copy.deepcopy(tree)))
        self.type = "AssetBundle"

    def tree(self):
        return copy.deepcopy(self._original)


class BuilderPass(unittest.TestCase):
    def test_two_aliases_into_one_bundle_keep_both(self):
        ptr = {"asset": {"m_FileID": 0, "m_PathID": 5}}
        bundles = {"S1": FakeObj("s1", [("S1", ptr)]), "S2": FakeObj("s2", [("S2", ptr)]), "T": FakeObj("t", [("T", ptr)])}
        loader = SimpleNamespace(owner_of=lambda p: p, objects_at=lambda p, kind: [bundles[p]],
                                 resolve=lambda obj, p: SimpleNamespace(type="GameObject"), ref_of=lambda sfile: sfile.name)
        refs, remaps, trees = set(), [], {}
        with patch.object(studio_outfits, "bundle_index", return_value=0), \
             patch.object(studio_outfits, "asset_record", side_effect=[1, 2, 3, 4]), \
             patch.object(studio_outfits, "asset_path_ids", return_value={1}):
            studio_outfits._alias_asset(loader, None, "S1", "T", refs, remaps, trees)
            studio_outfits._alias_asset(loader, None, "S2", "T", refs, remaps, trees)
        final = bundles["T"].saved[-1]["m_Container"]
        self.assertEqual([k for k, _ in final], ["T", "S1", "S2"])  # without the working copy: T, S2
        self.assertEqual(remaps, [(1, 2), (3, 4)])

    def contribute(self, choices, art=None, timelines=()):
        found = {"appearances": APPEARANCES, "options": []}
        resolve = lambda f, c: {**c, "source_part_asset": "x", "target_part_asset": "y"}  # noqa: E731
        aliased = []
        plans = [{"id": c["id"], "source": studio_appearance_runtime.relative(c["source_prefab"]), "direct": True}
                 for c in ss.precedence(APPEARANCES, choices)]
        with patch.object(studio_outfits, "discover", return_value=found), \
             patch.object(studio_outfits, "resolve_choice", side_effect=resolve), \
             patch.object(studio_outfits.Manifest, "load", return_value=object()), \
             patch.object(studio_outfits, "current_manifest", return_value=Path("m")), \
             patch.object(studio_outfits, "original_path", side_effect=lambda g, p: p), \
             patch.object(studio_appearance_runtime, "bindings", return_value=(None, None, plans)), \
             patch.object(studio_appearance_runtime, "ui_pairs", return_value=list(timelines)), \
             patch.object(studio_outfits, "ui_art_pairs", side_effect=lambda l, m: (art or {}).get(m["source_skin"], [])), \
             patch.object(studio_outfits, "art_sprites", return_value=[]), \
             patch.object(studio_outfits, "art_texture", return_value=None), \
             patch.object(studio_outfits, "replace_packed_art", return_value=False), \
             patch.object(studio_outfits, "_alias_asset", side_effect=lambda l, m, s, t, *a: aliased.append((s, t))):
            notes = []
            studio_outfits.contribute(SimpleNamespace(install=None), choices, notes.append)
        return aliased, notes

    def test_several_slots_of_one_character_build_together(self):
        choices = [swap("101010", "012", "101010", "011"), swap("101010", "006", "101010", "018")]
        art = {"07_cloth_006": [("portrait_101010.png", "portrait_101029.png")],
               "07_cloth_012": [("portrait_101010.png", "portrait_101019.png"), ("dorm_icon_101010.png", "dorm_icon_x.png")]}
        timelines = [("101010/pre_1_07_101010", "tl/a", "tl/b"), ("101010/pre_1_07_101019_t1", "tl/a", "tl/c")]
        aliased, notes = self.contribute(choices, art, timelines)
        # the default gameplay slot owns the shared portrait and timeline; the dorm slot keeps its own icon
        self.assertEqual(aliased, [("portrait_101010.png", "portrait_101029.png"), ("dorm_icon_101010.png", "dorm_icon_x.png"),
                                   ("tl/a", "tl/b")])
        self.assertEqual(len(notes), 2)
        self.assertTrue(all("follows 101010/pre_1_07_101010" in n for n in notes))

    def test_same_slot_twice_and_chains_are_refused_before_building(self):
        with self.assertRaisesRegex(ValueError, "2 enabled replacements"):
            self.contribute([swap("109002", "018", "109002", "090"), swap("109002", "018", "109002", "079")])
        with self.assertRaisesRegex(ValueError, "Chained or swapped"):
            self.contribute([swap("101010", "006", "101010", "018"), swap("101010", "018", "101010", "011")])

    def test_shared_donor_paths_are_aliased_once(self):
        choices = [swap("109002", "018", "109002", "090"), swap("109002", "079", "109002", "090")]
        art = {s: [("portrait_109002.png", "portrait_109002_p1.png")] for s in ("04_cloth_018", "04_cloth_079")}
        aliased, notes = self.contribute(choices, art)
        self.assertEqual(aliased.count(("portrait_109002.png", "portrait_109002_p1.png")), 1)
        self.assertEqual(notes, [])  # same donor: nothing to report


class ServiceStatus(unittest.TestCase):
    def test_two_slots_of_one_character_can_be_enabled_together(self):
        import tempfile
        sys.path.insert(0, str(APP))
        import service
        from ap_modding import installer, launcher_api
        with tempfile.TemporaryDirectory(dir=os.environ.get("STUDIO_TEST_ROOT")) as work:
            root = Path(work)
            (root / "workspace").mkdir()
            (root / "workspace/catalog.sqlite").touch()
            folders = []
            for name, choice in (("Tushan_outfit_006_to_018", swap("101010", "006", "101010", "018")),
                                 ("Tushan_outfit_012_to_011", swap("101010", "012", "101010", "011"))):
                folder = root / "workspace/mods" / name
                folder.mkdir(parents=True)
                (folder / "mod.json").write_text(json.dumps(swap_mod(choice)), "utf-8")
                folders.append(folder)
            options = [{**swap_mod(c)["outfit_swaps"][0], "source_name": "a", "target_name": "b"}
                       for c in (swap("101010", "006", "101010", "018"), swap("101010", "012", "101010", "011"))]
            enabled = {"asset": [f.name for f in folders]}
            with patch.object(service, "EDITOR", root), patch.object(service, "DATA", root / "data"), \
                 patch.object(service, "settings", return_value=enabled), patch.object(service, "install", return_value=None), \
                 patch.object(installer, "recovery_pending", return_value=False), \
                 patch.object(service, "core", return_value={"mods": []}), \
                 patch.object(launcher_api, "characters", return_value={"characters": []}), \
                 patch.object(selection, "list_mods", return_value=folders), \
                 patch.object(studio_outfits, "discover", return_value={"options": options, "appearances": APPEARANCES, "unavailable": []}), \
                 patch.object(service, "session_state", return_value={"active": False}), \
                 patch.object(service, "game_is_running", return_value=False):
                result = service.status()
        targets = [set(m["targets"]) for m in result["assetMods"]]
        self.assertFalse(targets[0] & targets[1])  # the UI keeps both enabled
        self.assertEqual([m["displayName"].split(" · ")[1] for m in result["assetMods"]], ["a (gameplay) → b", "a (pajamas) → b"])
        slots = result["outfitSlots"]
        self.assertEqual(slots["conflicts"], [])
        tushan = next(c for c in slots["characters"] if c["id"] == "101010")
        self.assertEqual([s["effective"] for s in tushan["gameplay"] + tushan["dorm"]],
                         ["replacement", "original", "replacement", "original"])


class ReviewCorrections(unittest.TestCase):
    """The single Codex correction pass (1.5 RC1)."""

    def test_hair_only_edit_listing_the_outfit_does_not_conflict(self):
        # 1.4 accepted it: the builder's rule counts only parts an edit changes
        hair_only = {"parts": ["Assets/ResourcesAssets/Character/Part/ast_1_04_cloth_018_lod0.asset",
                               "Assets/ResourcesAssets/Character/Part/ast_1_04_hair_031_lod0.asset"],
                     "edits": [{"part": "Assets/ResourcesAssets/Character/Part/ast_1_04_hair_031_lod0.asset"}]}
        mods = {"hair": hair_only, "swap": swap_mod(swap("109002", "018", "109002", "090"))}
        self.assertEqual(ss.configurations(APPEARANCES, mods, set(mods))["conflicts"], [])
        jiggle = {**hair_only, "jiggle": {"bust": 1}}  # jiggle goes to the outfit: a real change
        self.assertTrue(ss.configurations(APPEARANCES, {**mods, "hair": jiggle}, set(mods))["conflicts"])

    def test_detail_paths_normalise_to_the_outfit_skin(self):
        for suffix in ("_lod0", "_extra", "_extramobile"):
            self.assertEqual(ss.skin_of(f"Assets/x/ast_1_04_cloth_018{suffix}.asset"), "04_cloth_018")
        extra = {"parts": ["Assets/ResourcesAssets/Character/Part/ast_1_04_cloth_018_extra.asset"],
                 "edits": [{"part": "Assets/ResourcesAssets/Character/Part/ast_1_04_cloth_018_extra.asset"}]}
        mods = {"extra": extra, "swap": swap_mod(swap("109002", "018", "109002", "090"))}
        self.assertIn("hide the edit", ss.configurations(APPEARANCES, mods, set(mods))["conflicts"][0])

    def test_alias_pass_continues_from_trees_the_edits_changed(self):
        ptr = {"asset": {"m_FileID": 0, "m_PathID": 5}}
        bundles = {"S": FakeObj("s", [("S", ptr)]), "T": FakeObj("t", [("T", ptr)])}
        loader = SimpleNamespace(owner_of=lambda p: p, objects_at=lambda p, kind: [bundles[p]],
                                 resolve=lambda obj, p: SimpleNamespace(type="GameObject"), ref_of=lambda sfile: sfile.name)
        edited = bundles["T"].tree()
        edited["m_Container"].append(("spring", ptr))  # an edit's new entry in the same AssetBundle
        trees = {(id(bundles["T"].sfile), 1): edited}
        with patch.object(studio_outfits, "bundle_index", return_value=0), \
             patch.object(studio_outfits, "asset_record", side_effect=[1, 2]), \
             patch.object(studio_outfits, "asset_path_ids", return_value={1}):
            studio_outfits._alias_asset(loader, None, "S", "T", set(), [], trees)
        self.assertEqual([k for k, _ in bundles["T"].saved[-1]["m_Container"]], ["T", "spring", "S"])

    def test_one_packed_sprite_reached_by_two_paths_is_written_once(self):
        sprite = SimpleNamespace(sfile=object(), reader=SimpleNamespace(path_id=9), tree=lambda: {})
        donor = SimpleNamespace(sfile=sprite.sfile, reader=SimpleNamespace(path_id=10), tree=lambda: {})
        choices = [swap("101010", "006", "101010", "018"), swap("101010", "012", "101010", "011")]
        art = {"07_cloth_006": [("a/portrait.png", "d/one.png")], "07_cloth_012": [("b/portrait_alias.png", "d/two.png")]}
        plans = [{"id": c["id"], "source": studio_appearance_runtime.relative(c["source_prefab"]), "direct": True} for c in choices]
        written, notes = [], []
        with patch.object(studio_outfits, "art_sprites", side_effect=lambda l, p: [sprite] if p[0] in "ab" else [donor]), \
             patch.object(studio_outfits, "replace_packed_art", side_effect=lambda l, s, t, *a: written.append((s, t)) or True), \
             patch.object(studio_outfits, "discover", return_value={"appearances": APPEARANCES, "options": []}), \
             patch.object(studio_outfits, "resolve_choice", side_effect=lambda f, c: c), \
             patch.object(studio_outfits.Manifest, "load", return_value=object()), \
             patch.object(studio_outfits, "current_manifest", return_value=Path("m")), \
             patch.object(studio_outfits, "original_path", side_effect=lambda g, p: p), \
             patch.object(studio_appearance_runtime, "bindings", return_value=(None, None, plans)), \
             patch.object(studio_appearance_runtime, "ui_pairs", return_value=[]), \
             patch.object(studio_outfits, "ui_art_pairs", side_effect=lambda l, m: art.get(m["source_skin"], [])), \
             patch.object(studio_outfits, "art_texture", return_value=None), \
             patch.object(studio_outfits, "_alias_asset"):
            studio_outfits.contribute(SimpleNamespace(install=None), choices, notes.append)
        self.assertEqual(written, [("a/portrait.png", "d/one.png")])
        self.assertEqual(len(notes), 1)

    def test_second_donor_edit_on_another_prefab_keeps_its_height(self):
        from ap_modding import character_height
        from ap_modding.proportions import normalized_proportions
        values = normalized_proportions({})
        specs = {"a": {"character_id": "109002", "scale": 1.1, "proportions": values, "prefab": P + "pre_1_04_109002.prefab"},
                 "b": {"character_id": "109002", "scale": 1.1, "proportions": values, "prefab": P + "pre_1_04_109002_p1.prefab"},
                 "c": {"character_id": "109002", "scale": 1.1, "proportions": values, "prefab": P + "pre_1_04_109002_p1.prefab"}}
        builders = {k: SimpleNamespace(dir=Path(k), mod={"k": k}) for k in specs}
        owners = {}
        with patch.object(character_height, "validate_height", side_effect=lambda mod: specs[mod["k"]]):
            for k in "abc":
                character_height.share_height(builders[k], owners, lambda _: None)
        self.assertFalse(getattr(builders["a"], "skip_shared_character_height", False))
        self.assertFalse(getattr(builders["b"], "skip_shared_character_height", False))
        self.assertEqual(builders["b"].skip_height_prefabs, {P + "pre_1_04_109002.prefab"})
        self.assertTrue(builders["c"].skip_shared_character_height)  # the same prefab is never scaled twice


class Wiring(unittest.TestCase):
    def test_slot_rules_are_builder_inputs_and_presets_are_not(self):
        modules = selection.builder_modules(Path(os.environ["LUKGG_EDITOR_SOURCE"]) / "ap_modding")
        self.assertIn("studio_slots", modules)
        self.assertNotIn("preset_store", modules)

    def test_service_uses_slot_targets_and_checks_before_building(self):
        service = (APP / "service.py").read_text("utf-8")
        self.assertNotIn("'outfit-owner:'", service)
        self.assertIn("'outfit-slot:'+studio_slots.slot_key(", service)
        self.assertIn("'outfitSlots':studio_slots.configurations(", service)
        prepare = service[service.index("def prepare("):service.index("def verify_prepared(")]
        self.assertLess(prepare.index("check_slot_conflicts(game,build)"), prepare.index("studio_cache.ensure_build("))


if __name__ == "__main__":
    unittest.main()
