"""0.1.0-alpha.3: cross-character UI timelines (Luruka 005 -> Lan Xiangzi 053 failed Prepare with
"Outfit asset types do not match: .../108002/timeline_UIDToE.playable").

The real assets (read-only probe of the client, 2026-12-01): every UI .playable address holds one
UnityEngine.Timeline.TimelineAsset (a MonoBehaviour) plus the AnimationClips its own tracks recorded.
Luruka's timeline_UIDToE records 2 clips, Lan Xiangzi's 1 (timeline_UIEToS: 10 against 2). The
type check demanded equal counts. A verified Timeline is now aliased whole (the donor TimelineAsset
and its own clips); everything else keeps the strict check."""
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, os.environ["LUKGG_EDITOR_SOURCE"])
from ap_modding import studio_outfits  # noqa: E402

SOURCE = "Assets/ResourcesAssets/Timeline/UI/Hero/108002/timeline_UIDToE.playable"
TARGET = "Assets/ResourcesAssets/Timeline/UI/Hero/101014/timeline_UIDToE.playable"


class Obj:
    def __init__(self, kind, tree=None):
        self.type, self._tree = kind, tree or {}
        self.sfile = object()

    def tree(self):
        return self._tree


class Reader:
    def __init__(self):
        self.saved = None
        self.path_id = id(self)

    def save_typetree(self, tree):
        self.saved = tree


class Bundle(Obj):
    def __init__(self, entries):
        super().__init__("AssetBundle", {"m_Container": entries})
        self.reader = Reader()


class Loader:
    """objects_at/resolve/owner_of/ref_of over in-memory bundles (pptr = {"m_PathID": n})."""
    def __init__(self, bundles, objects):
        self.bundles, self.objects = bundles, objects

    def owner_of(self, path):
        return path.split("/")[-2]

    def objects_at(self, path, kind):
        return [self.bundles[self.owner_of(path)]]

    def resolve(self, owner, pptr):
        return self.objects.get(pptr.get("m_PathID"))

    def ref_of(self, sfile):
        return "ref"


def script(namespace, name):
    return Obj("MonoScript", {"m_Namespace": namespace, "m_ClassName": name})


def build(source_kinds, donor_kinds, timeline_class=("UnityEngine.Timeline", "TimelineAsset")):
    objects, n = {1000: script(*timeline_class)}, [0]

    def entries(path, kinds):
        out = []
        for kind in kinds:
            n[0] += 1
            tree = {"m_Script": {"m_PathID": 1000}} if kind == "MonoBehaviour" else {}
            objects[n[0]] = Obj(kind, tree)
            out.append((path, {"asset": {"m_PathID": n[0]}}))
        return out

    bundles = {"108002": Bundle(entries(SOURCE, source_kinds)), "101014": Bundle(entries(TARGET, donor_kinds))}
    return Loader(bundles, objects), bundles


def alias(loader, notes=None):
    with patch.object(studio_outfits, "asset_record", return_value=0), \
            patch.object(studio_outfits, "bundle_index", return_value=0), \
            patch.object(studio_outfits, "asset_path_ids", return_value=[]):
        refs, remaps = set(), []
        studio_outfits._alias_asset(loader, None, SOURCE, TARGET, refs, remaps, {}, notes)
        return refs, remaps


class TimelineAliasTests(unittest.TestCase):
    def test_luruka_to_lan_xiangzi_timeline_is_aliased_whole(self):
        loader, bundles = build(["MonoBehaviour", "AnimationClip", "AnimationClip"], ["MonoBehaviour", "AnimationClip"])
        notes = []
        refs, _ = alias(loader, notes)
        saved = bundles["101014"].reader.saved["m_Container"]
        added = [value for key, value in saved if key == SOURCE]
        donor = [value for key, value in saved if key == TARGET]
        self.assertEqual(added, donor)  # the donor TimelineAsset and its own clip, in container order
        self.assertEqual([loader.resolve(None, v["asset"]).type for v in added], ["MonoBehaviour", "AnimationClip"])
        self.assertIn("used whole (1 recorded clips; the original has 2)", notes[0])
        self.assertEqual(refs, {"ref"})

    def test_equal_timelines_are_unchanged(self):
        loader, bundles = build(["MonoBehaviour", "AnimationClip"], ["MonoBehaviour", "AnimationClip"])
        notes = []
        alias(loader, notes)
        self.assertEqual(notes, [])
        saved = bundles["101014"].reader.saved["m_Container"]
        self.assertEqual([v for k, v in saved if k == SOURCE], [v for k, v in saved if k == TARGET])

    def test_a_monobehaviour_that_is_not_a_timeline_keeps_the_strict_check(self):
        loader, _ = build(["MonoBehaviour", "AnimationClip", "AnimationClip"], ["MonoBehaviour", "AnimationClip"],
                          timeline_class=("Game.UI", "SomeConfig"))
        with self.assertRaisesRegex(ValueError, "types do not match.*has .*the donor"):
            alias(loader)

    def test_other_asset_types_are_never_aliased_loosely(self):
        loader, _ = build(["MonoBehaviour", "Texture2D"], ["MonoBehaviour", "AnimationClip"])
        with self.assertRaisesRegex(ValueError, "types do not match"):
            alias(loader)
        loader, _ = build(["MonoBehaviour", "AnimationClip"], ["MonoBehaviour", "MonoBehaviour", "AnimationClip"])
        with self.assertRaisesRegex(ValueError, "types do not match"):
            alias(loader)  # two TimelineAssets at one address: not a verified timeline

    def test_equal_pairs_never_consult_the_timeline_script(self):
        loader, bundles = build(["MonoBehaviour", "AnimationClip"], ["MonoBehaviour", "AnimationClip"])
        del loader.objects[1000]  # an unreadable script must not break a pair that matched before
        alias(loader)
        self.assertEqual(len([k for k, _ in bundles["101014"].reader.saved["m_Container"] if k == SOURCE]), 2)

    def test_same_container_timeline_takes_the_donor_group_in_place(self):
        loader, bundles = build(["MonoBehaviour", "AnimationClip", "AnimationClip"], ["MonoBehaviour", "AnimationClip"])
        bundle = bundles["101014"]
        bundle._tree["m_Container"] = bundles["108002"].tree()["m_Container"] + bundle.tree()["m_Container"]
        loader.owner_of = lambda path: "101014"
        notes = []
        alias(loader, notes)
        saved = bundle.reader.saved["m_Container"]
        self.assertEqual([v for k, v in saved if k == SOURCE], [v for k, v in saved if k == TARGET])
        self.assertEqual([k for k, _ in saved][:2], [SOURCE, SOURCE])  # in the source group's place
        self.assertEqual(len(notes), 1)

    def test_failures_name_the_replacement_and_role(self):
        source = (Path(studio_outfits.__file__)).read_text("utf-8")
        self.assertIn("raise described(by_slot.get(owner,matches[0]),'character UI timeline'", source)
        self.assertIn("raise described(match,'character artwork'", source)


if __name__ == "__main__":
    unittest.main()
