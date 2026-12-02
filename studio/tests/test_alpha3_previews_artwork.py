"""0.1.0-alpha.3: edited-appearance previews (separate cache, revisions, queue, stale results) and
in-game artwork mappings (verified client references only; consistent fallback)."""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, os.environ["LUKGG_EDITOR_SOURCE"])
from ap_modding import studio_artwork, studio_edit_previews as previews  # noqa: E402

STUDIO = Path(__file__).resolve().parents[1]


class Tables:
    def __init__(self, rows):
        self._rows = rows

    def rows(self, name):
        return self._rows.get(name, [])


def model(cid, variant, kind, **extra):
    return {"id": cid, "variant": variant, "prefab": f"P/{variant}.prefab", "kind": kind, **extra}


# Abby (default + wardrobe alternate), Tushan (alternate named by its own model id, two pajamas),
# Chiyo (no client rows at all: exact id + prefab suffix), Shalle 090 (alternate without rows).
MODELS = [
    model("107003", "pre_1_02_107003", "default", clothing_id=107003),
    model("107003", "pre_1_02_107003_p1", "alternate", clothing_id=1070031),
    model("107003", "pre_1_02_107005_t1", "dorm"),
    model("101010", "pre_1_07_101010", "default", clothing_id=101010),
    model("101010", "pre_1_07_101029", "alternate", clothing_id=1010101),
    model("101010", "pre_1_07_101019_t1", "dorm"),
    model("101010", "pre_1_07_101019", "dorm-special", pajama_item=4000002),
    model("104001", "pre_1_06_104001", "default"),
    model("104001", "pre_1_06_104001_p1", "alternate"),
    model("109002", "pre_1_04_109002", "default", clothing_id=109002),
    model("109002", "pre_1_04_109002_p1", "alternate"),
    model("199001", "pre_1_06_199001", "default"),  # a player character: no avatar list, no icon file
]
AVATAR = "UI/Texture/HeroL/tex_icon_hero_l_{0}.png,UI/Icon/HeroM/tex_icon_hero_m_{0}.png,UI/Icon/HeroS/tex_icon_hero_s_{0}.png"
TABLES = Tables({
    "hero_clothing": [{"clothingid": 107003, "avatarTexture": AVATAR.format("107003")},
                      {"clothingid": 1070031, "avatarTexture": AVATAR.format("107003_p1")},
                      {"clothingid": 101010, "avatarTexture": AVATAR.format("101010")},
                      {"clothingid": 1010101, "avatarTexture": AVATAR.format("101029")},
                      {"clothingid": 109002, "avatarTexture": AVATAR.format("109002")}],
    "common_item": [{"id": 4000002, "icon": "UI/Icon/Item/tex_icon_item_pajamas_101010.png"}],
})
CATALOG = {p.casefold(): "Assets/Arts/" + p for p in [
    "UI/Icon/HeroS/tex_icon_hero_s_107003.png", "UI/Icon/HeroM/tex_icon_hero_m_107003.png", "UI/Icon/HeroM/tex_icon_hero_m_107003_p1.png",
    "UI/Icon/HeroS/tex_icon_hero_s_101010.png", "UI/Icon/HeroM/tex_icon_hero_m_101010.png", "UI/Icon/HeroM/tex_icon_hero_m_101029.png",
    "UI/Icon/Item/tex_icon_item_pajamas_101010.png", "UI/Icon/HeroS/tex_icon_hero_s_104001.png", "UI/Icon/HeroM/tex_icon_hero_m_104001.png",
    "UI/Icon/HeroM/tex_icon_hero_m_104001_p1.png", "UI/Icon/HeroS/tex_icon_hero_s_109002.png", "UI/Icon/HeroM/tex_icon_hero_m_109002.png",
    "UI/Icon/HeroM/tex_icon_hero_m_109002_p1.png", "UI/Icon/HeroM/tex_icon_hero_m_109002_p2.png"]}


class ArtworkMappingTests(unittest.TestCase):
    def setUp(self):
        self.map = studio_artwork.mapping(MODELS, TABLES, lambda p: CATALOG.get(str(p).casefold()))

    def icon(self, variant):
        return (self.map["appearances"].get(variant) or {}).get("icon")

    def test_portraits_from_the_default_outfit_or_the_exact_id(self):
        chars = self.map["characters"]
        self.assertEqual(chars["107003"]["source"], "hero_clothing.avatarTexture")
        self.assertTrue(chars["107003"]["portrait"].endswith("HeroS/tex_icon_hero_s_107003.png"))
        self.assertEqual(chars["104001"]["source"], "exact character id")  # Chiyo has no client rows
        self.assertNotIn("199001", chars)  # nothing fabricated

    def test_gameplay_outfits_use_their_own_avatar(self):
        self.assertTrue(self.icon("pre_1_02_107003").endswith("tex_icon_hero_m_107003.png"))
        self.assertTrue(self.icon("pre_1_02_107003_p1").endswith("tex_icon_hero_m_107003_p1.png"))
        # Tushan's alternate is named after its own model id, not "_p1": only the table knows
        self.assertTrue(self.icon("pre_1_07_101029").endswith("tex_icon_hero_m_101029.png"))
        # row-less alternates: the prefab's own suffix (never a neighbouring _p2)
        self.assertTrue(self.icon("pre_1_04_109002_p1").endswith("tex_icon_hero_m_109002_p1.png"))
        self.assertTrue(self.icon("pre_1_06_104001_p1").endswith("tex_icon_hero_m_104001_p1.png"))

    def test_pajamas(self):
        self.assertTrue(self.icon("pre_1_07_101019").endswith("tex_icon_item_pajamas_101010.png"))
        self.assertIsNone(self.icon("pre_1_07_101019_t1"))  # default pajamas: the UI's glyph
        self.assertIsNone(self.icon("pre_1_02_107005_t1"))
        self.assertIsNone(self.icon("pre_1_06_199001"))

    def test_starborn_uses_the_clothing_item_row_naming_its_exact_prefab(self):
        """alpha.4: player outfits have no hero rows; the clothing_item row names each prefab."""
        models = [model("199001", "pre_1_06_199001", "default", clothing_item_id=10001),
                  model("199001", "pre_1_06_199001_p1", "alternate", clothing_item_id=10002),
                  model("199002", "pre_1_15_199002", "default", clothing_item_id=10001),
                  model("199002", "pre_1_15_199002_p1", "alternate", clothing_item_id=99)]  # wrong row: nothing
        rows = Tables({"clothing_item": [
            {"id": 10001, "clothingAvatarF": "pre_1_06_199001", "previewF": "UI/Icon/AvatarIcon/tex_icon_avatar_199001_cloth_01.png",
             "clothingAvatarM": "pre_1_15_199002", "previewM": "UI/Icon/AvatarIcon/tex_icon_avatar_199002_cloth_01.png"},
            {"id": 10002, "clothingAvatarF": "pre_1_06_199001_p1", "previewF": "UI/Icon/AvatarIcon/tex_icon_avatar_199001_cloth_02.png",
             "clothingAvatarM": "pre_1_15_199002_p1", "previewM": "UI/Icon/AvatarIcon/tex_icon_avatar_199002_cloth_02.png"},
            {"id": 99, "clothingAvatarF": "pre_1_06_101003", "previewF": "UI/Icon/AvatarIcon/other.png"}],
            "playercard_dress": [{"id": 10154, "profilepic": "UI/Texture/HeroL/tex_icon_hero_l_grade_199001.png"}]})
        catalog = {p.casefold(): "Assets/Arts/" + p for p in [
            "UI/Icon/AvatarIcon/tex_icon_avatar_199001_cloth_01.png", "UI/Icon/AvatarIcon/tex_icon_avatar_199001_cloth_02.png",
            "UI/Icon/AvatarIcon/tex_icon_avatar_199002_cloth_01.png", "UI/Icon/AvatarIcon/other.png",
            "UI/Texture/HeroL/tex_icon_hero_l_grade_199001.png", "UI/Texture/HeroL/tex_icon_hero_l_grade_199002.png"]}
        found = studio_artwork.mapping(models, rows, lambda p: catalog.get(str(p).casefold()))
        self.assertTrue(found["characters"]["199001"]["portrait"].endswith("tex_icon_hero_l_grade_199001.png"))
        self.assertNotIn("199002", found["characters"])  # the file exists, but no client row references it
        self.assertTrue(found["appearances"]["pre_1_06_199001"]["icon"].endswith("tex_icon_avatar_199001_cloth_01.png"))
        self.assertTrue(found["appearances"]["pre_1_06_199001_p1"]["icon"].endswith("tex_icon_avatar_199001_cloth_02.png"))
        self.assertEqual(found["appearances"]["pre_1_06_199001_p1"]["source"], "clothing_item.preview")
        self.assertNotIn("pre_1_15_199002_p1", found["appearances"])  # its row names another prefab

    def test_artwork_is_not_a_builder_input(self):
        from ap_modding import selection
        modules = selection.builder_modules(Path(selection.__file__).parent)
        self.assertNotIn("studio_artwork", modules)
        self.assertNotIn("studio_edit_previews", modules)


class EditPreviewQueueTests(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.TemporaryDirectory(dir=os.environ.get("LUKGG_TEST_ROOT"))
        self.ws = Path(self.work.name)
        for name in ("lan_xiangzi_053", "minamoto_chiyo_012", "shal_090"):
            (self.ws / "mods" / name).mkdir(parents=True)
            (self.ws / "mods" / name / "mod.json").write_text(json.dumps({"parts": []}), "utf-8")
            (self.ws / "edits").mkdir(exist_ok=True)
            (self.ws / "edits" / f"{name}.blend").write_bytes(b"project " + name.encode())
        (self.ws / "mods" / "Abby_swap").mkdir()
        (self.ws / "mods" / "Abby_swap" / "mod.json").write_text(json.dumps({"kind": "character-swap"}), "utf-8")
        self.recipe = patch.object(previews, "recipe", return_value="r1")
        self.recipe.start()

    def tearDown(self):
        self.recipe.stop()
        self.work.cleanup()

    def publish(self, name, rev=None):
        """What render_one's publication writes (images + index entry)."""
        index = previews._read(self.ws / "launcher/edit-previews.json", {})
        folder = self.ws / "launcher/edit-previews"
        folder.mkdir(parents=True, exist_ok=True)
        entry = {"revision": rev or previews.revision(self.ws, name)}
        for view in ("front", "back"):
            (folder / f"{name}_{view}.png").write_bytes(b"png")
            entry[view] = f"{name}_{view}.png"
        index.setdefault("entries", {})[name] = entry
        previews._atomic(self.ws / "launcher/edit-previews.json", index)

    def test_queue_only_edits_with_projects_priority_first_and_once(self):
        order = previews.request(self.ws, first="shal_090")
        self.assertEqual(order, ["shal_090", "lan_xiangzi_053", "minamoto_chiyo_012"])  # no replacement entries
        self.assertEqual(previews.request(self.ws, first="minamoto_chiyo_012")[0], "minamoto_chiyo_012")
        self.assertEqual(len(previews.request(self.ws)), 3)  # a shared donor is queued once

    def test_published_preview_is_current_until_a_new_save(self):
        self.publish("minamoto_chiyo_012")
        snap = previews.snapshot(self.ws)
        self.assertIn("minamoto_chiyo_012", snap["entries"])
        self.assertNotIn("minamoto_chiyo_012", previews.request(self.ws))
        time.sleep(0.01)
        (self.ws / "edits/minamoto_chiyo_012.blend").write_bytes(b"a newer save")
        self.assertNotIn("minamoto_chiyo_012", previews.snapshot(self.ws)["entries"])  # never shown as current
        self.assertIn("minamoto_chiyo_012", previews.request(self.ws))

    def test_reset_edit_drops_its_preview_and_nothing_else(self):
        self.publish("minamoto_chiyo_012")
        self.publish("shal_090")
        import shutil
        shutil.rmtree(self.ws / "mods/minamoto_chiyo_012")
        (self.ws / "edits/minamoto_chiyo_012.blend").unlink()
        previews.request(self.ws)
        snap = previews.snapshot(self.ws)
        self.assertNotIn("minamoto_chiyo_012", snap["entries"])
        self.assertIn("shal_090", snap["entries"])
        self.assertFalse((self.ws / "launcher/edit-previews/minamoto_chiyo_012_front.png").exists())

    def test_a_stale_render_is_discarded_and_requeued(self):
        def blender(*args, **kwargs):  # the save changes while the "render" runs
            (self.ws / "edits/shal_090.blend").write_bytes(b"saved during the render")
            raise AssertionError("not reached")
        rendered = {}

        class Run:
            returncode = 0
            stdout = stderr = ""

        def fake_run(cmd, **kwargs):
            job = json.loads(Path(cmd[-1]).read_text("utf-8"))
            from PIL import Image
            for view in ("front", "back"):
                Image.new("RGBA", (720, 960), (0, 0, 0, 0)).save(job[view])
                im = Image.open(job[view]); im.close()
            # a real silhouette inside the frame
            from PIL import ImageDraw
            for view in ("front", "back"):
                im = Image.open(job[view]).copy(); ImageDraw.Draw(im).rectangle((100, 100, 600, 900), fill=(9, 9, 9, 255)); im.save(job[view])
            Path(job["proof"]).write_text(json.dumps({"materialsReplaced": 3, "editorLoaded": False}), "utf-8")
            (self.ws / "edits/shal_090.blend").write_bytes(b"saved during the render")
            rendered["ok"] = True
            return Run()
        (self.ws / "launcher").mkdir(exist_ok=True)
        (self.ws / "launcher/preview-gallery.json").write_text(json.dumps({"entries": {"x": {"skin": "04_cloth_090", "parts": ["a"]}}}), "utf-8")
        (self.ws / "mods/shal_090/mod.json").write_text(json.dumps({"parts": ["Assets/x/ast_1_04_cloth_090_lod0.asset"]}), "utf-8")
        with patch("subprocess.run", fake_run), patch("ap_modding.library.find_blender", return_value=Path("blender.exe")):
            result = previews.render_one(self.ws, "shal_090", log=lambda *_: None, materials=lambda parts, out: Path(out).write_bytes(b"glb"))
        self.assertTrue(rendered.get("ok"))
        self.assertTrue(result.get("stale"))
        self.assertNotIn("shal_090", previews.snapshot(self.ws)["entries"])
        self.assertIn("shal_090", json.loads((self.ws / "launcher/edit-preview-queue.json").read_text("utf-8"))["order"])

    def test_missing_reference_defers_and_requeues_once_it_exists(self):
        (self.ws / "launcher").mkdir(exist_ok=True)
        (self.ws / "mods/shal_090/mod.json").write_text(json.dumps({"parts": ["Assets/x/ast_1_04_cloth_090_lod0.asset"]}), "utf-8")
        result = previews.render_one(self.ws, "shal_090", log=lambda *_: None, materials=lambda parts, out: None)
        self.assertTrue(result.get("deferred"))
        snap = previews.snapshot(self.ws)
        self.assertIn("shal_090", snap["deferred"])
        self.assertNotIn("shal_090", snap["failed"])
        self.assertNotIn("shal_090", previews.request(self.ws, names=["shal_090"]))  # still no reference
        (self.ws / "launcher/preview-gallery.json").write_text(json.dumps({"entries": {"x": {"skin": "04_cloth_090", "parts": ["a"]}}}), "utf-8")
        self.assertIn("shal_090", previews.request(self.ws, names=["shal_090"]))  # the reference exists now

    def test_failures_keep_a_reason_and_are_retried_later(self):
        (self.ws / "launcher").mkdir(exist_ok=True)
        rev = previews.revision(self.ws, "shal_090")
        previews._record_failure(previews._paths(self.ws), "shal_090", rev, RuntimeError("blender crashed"))
        self.assertEqual(previews.snapshot(self.ws)["failed"]["shal_090"], "blender crashed")
        self.assertNotIn("shal_090", previews.request(self.ws, names=["shal_090"]))  # not in a loop
        index = json.loads((self.ws / "launcher/edit-previews.json").read_text("utf-8"))
        index["failed"]["shal_090"]["time"] -= previews.RETRY_AFTER + 1
        (self.ws / "launcher/edit-previews.json").write_text(json.dumps(index), "utf-8")
        self.assertIn("shal_090", previews.request(self.ws, names=["shal_090"]))

    def test_a_missing_image_is_rendered_again(self):
        self.publish("shal_090")
        (self.ws / "launcher/edit-previews/shal_090_back.png").unlink()
        self.assertNotIn("shal_090", previews.snapshot(self.ws)["entries"])
        self.assertIn("shal_090", previews.request(self.ws, names=["shal_090"]))

    def test_worker_takes_work_queued_during_its_shutdown_and_keeps_crashed_jobs(self):
        previews.request(self.ws, names=["shal_090"])
        seen = []

        def render(workspace, name, log, materials):
            seen.append(name)
            if len(seen) == 1:  # another request arrives while the first job runs
                previews.request(self.ws, names=["minamoto_chiyo_012"])
            return {"name": name, "seconds": 0}
        with patch.object(previews, "render_one", render):
            previews.worker(self.ws)
        self.assertEqual(seen, ["shal_090", "minamoto_chiyo_012"])
        self.assertEqual(json.loads((self.ws / "launcher/edit-preview-queue.json").read_text("utf-8"))["order"], [])
        previews.request(self.ws, names=["lan_xiangzi_053"])

        def crash(*args):
            raise SystemExit("worker killed")
        with patch.object(previews, "render_one", crash), self.assertRaises(SystemExit):
            previews.worker(self.ws)
        self.assertFalse(previews.worker_running(self.ws))  # the lock went with the process
        self.assertIn("lan_xiangzi_053", json.loads((self.ws / "launcher/edit-preview-queue.json").read_text("utf-8"))["order"])


class ServiceWiringTests(unittest.TestCase):
    def test_preview_worker_reads_game_files_only_under_the_guard(self):
        source = (STUDIO / "app/service.py").read_text("utf-8")
        worker = source[source.index("def edit_previews(action,request):"):source.index("def foreground_access")]
        self.assertIn("with reference_access(game,recovery):", worker)
        self.assertLess(worker.index("with reference_access"), worker.index("PreviewExporter(loader).export"))
        self.assertIn("'artwork':artwork_files(),", source)


if __name__ == "__main__":
    unittest.main()
