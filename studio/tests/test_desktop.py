"""Desktop service boundaries and no-build launch checks. Never launches the real game.

Batch D removed native mod loading, capture tools, native shape export, user-facing .azmod
import/export and selection profiles; these tests check that they stay removed and that the
automatic selection persistence keeps earlier prepared selections and settings compatible."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
import service
import library_items

STUDIO=Path(__file__).resolve().parents[1]


class LaunchTests(unittest.TestCase):
    def test_outfit_display_names_do_not_replace_core_status(self):
        from ap_modding import installer,launcher_api,selection,studio_outfits
        with tempfile.TemporaryDirectory(dir=os.environ.get('STUDIO_TEST_ROOT'))as work:
            root=Path(work);(root/'workspace').mkdir();(root/'workspace/catalog.sqlite').touch()
            folder=root/'workspace/mods/legacy_name';folder.mkdir(parents=True)
            swap={'id':'109002','source_prefab':'base','target_prefab':'alternate','source_skin':'04_cloth_018','target_skin':'04_cloth_090'}
            (folder/'mod.json').write_text(json.dumps({'kind':'outfit-swap','outfit_swaps':[swap],'parts':[]}))
            option={**swap,'name':'Shalle','source_name':'Oath to Dance in the Sky','target_name':'Additional model variant'}
            with patch.object(service,'EDITOR',root),patch.object(service,'DATA',root/'data'), \
                 patch.object(service,'settings',return_value={}),patch.object(service,'install',return_value=None), \
                 patch.object(installer,'recovery_pending',return_value=False), \
                 patch.object(service,'core',return_value={'mods':[{'id':'localization','options':[{'value':'en','label':'English'}]}]}), \
                 patch.object(launcher_api,'characters',return_value={'characters':[]}), \
                 patch.object(selection,'list_mods',return_value=[folder]), \
                 patch.object(studio_outfits,'discover',return_value={'options':[option],'appearances':[],'unavailable':[]}), \
                 patch.object(service,'session_state',return_value={'active':False}), \
                 patch.object(service,'game_is_running',return_value=False):
                result=service.status()
                self.assertEqual(result['languages'][0]['label'],'English')
                self.assertEqual(result['assetMods'][0]['name'],'legacy_name')
                self.assertEqual(result['assetMods'][0]['displayName'],'Shalle · Oath to Dance in the Sky → Additional model variant')

    def test_session_update_does_not_scan_catalog_or_install_resources(self):
        with patch.object(service,"session_state",return_value={"phase":"running","active":True}), \
             patch.object(service,"game_is_running",return_value=True), \
             patch.object(service,"install",side_effect=AssertionError("No install discovery for quiet status")), \
             patch.object(service,"core",side_effect=AssertionError("No translation verification for quiet status")):
            result=service.execute("session-status",{})
            self.assertTrue(result["gameRunning"])
            self.assertTrue(result["session"]["active"])

    def test_dead_watcher_allows_recovery_only_after_game_is_closed(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get("LUKGG_TEST_ROOT"))as work:
            root=Path(work)
            with patch.object(service,"DATA",root),patch.object(service,"process_alive",return_value=False):
                service.write(root/"session.json",{"phase":"running","watcher_pid":12345,"time":0})
                with patch.object(service,"game_is_running",return_value=True):
                    self.assertTrue(service.session_state()["active"])
                    self.assertEqual(service.session_state()["phase"],"orphaned-running")
                with patch.object(service,"game_is_running",return_value=False):
                    self.assertFalse(service.session_state()["active"])
                    self.assertEqual(service.session_state()["phase"],"recovery-needed")

    def test_unprepared_start_never_launches_or_builds(self):
        wanted={"gameDir":"C:/game","asset":[],"native":[],"language":"en","noFade":True,"nativeLoader":False,"closeOnStart":False,"capture":False}
        with patch.object(service,"require_idle"),patch.object(service,"settings",return_value=wanted), \
             patch.object(service,"verify_prepared",side_effect=RuntimeError("Prepare first")), \
             patch.object(service.subprocess,"Popen")as spawn:
            with self.assertRaisesRegex(RuntimeError,"Prepare first"):service.start(wanted)
            spawn.assert_not_called()

    def test_close_option_does_not_invalidate_prepared_content(self):
        a={"gameDir":"C:/game","asset":[],"native":[],"language":"en","noFade":True,"nativeLoader":False,"closeOnStart":False,"capture":False}
        b={**a,"closeOnStart":True}
        self.assertEqual(service.signature(a),service.signature(b))


class RemovedNativeTests(unittest.TestCase):
    def test_native_loader_sources_and_pins_are_gone(self):
        for name in ("app/native_mods.py","app/native_shapes.py","app/NativeHost.cs","app/native.manifest","native-runtime.json"):
            self.assertFalse((STUDIO/name).exists(),name)
        build=(STUDIO/"build.ps1").read_text("utf-8");setup=(STUDIO/"setup.ps1").read_text("utf-8")
        self.assertNotIn("NativeHost",build)
        for word in ("APMI","3dmloader","ReShade-Launcher","native-runtime"):
            self.assertNotIn(word,setup)
        for word in ("NativeMods","PrepareCapture","IndexCapture","ImportAsset","ExportAsset","ProfileChoice","NativeLoader"):
            self.assertNotIn(word,(STUDIO/"app/Window.xaml").read_text("utf-8"))

    def test_removed_actions_are_refused(self):
        with patch.object(service,"install",return_value=None),patch.object(service,"require_recovered"):
            for action in ("native-import","capture-index","capture-prepare","asset-import","asset-export",
                           "native-shape-check","native-shape-export","profile-save","profile-load"):
                with self.subTest(action=action),self.assertRaisesRegex(ValueError,"Unknown LUK.GG action"):
                    service.execute_action(action,{"name":"x","file":"x","folder":"x"})

    def test_selection_never_loads_native_and_keeps_stored_choices(self):
        stored={"gameDir":"C:/game","asset":["a"],"native":["Old native mod"],"nativeLoader":True,"language":"en","noFade":True,"closeOnStart":False,"capture":True}
        with patch.object(service,"settings",return_value=stored):
            value=service.request_selection({"asset":["a","b"],"assetOff":["c"],"charactersOff":["107002"],"nativeLoader":True,"capture":True})
        self.assertFalse(value["nativeLoader"]);self.assertFalse(value["capture"])
        self.assertEqual(value["native"],["Old native mod"])  # kept for rollback, never loaded
        self.assertEqual((value["asset"],value["assetOff"],value["charactersOff"]),(["a","b"],["c"],["107002"]))
        with patch.object(service,"settings",return_value=stored),self.assertRaisesRegex(ValueError,"both on and parked"):
            service.request_selection({"asset":["a"],"assetOff":["a"]})
        with patch.object(service,"settings",return_value=stored),self.assertRaises(ValueError):
            service.request_selection({"language":"../x"})

    def test_prepared_signature_is_unchanged_from_1_5(self):
        before={"gameDir":"C:/game","asset":["a"],"native":[],"language":"en","noFade":True,"nativeLoader":False,"capture":False,"closeOnStart":False}
        with patch.object(service,"settings",return_value=before):
            after=service.request_selection({"asset":["a"]})
        self.assertEqual(service.signature(before),service.signature(after))  # a 1.5 Prepare stays valid

    def test_selection_save_persists_without_preparing(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get("LUKGG_TEST_ROOT"))as work:
            root=Path(work);stored={"gameDir":"C:/game","asset":[],"native":[],"nativeLoader":False,"language":"en","noFade":True,"closeOnStart":False,"capture":False}
            # Batch D correction: real library folders (mocking list_mods hid the relative-path reset)
            for n in ("edit_a","swap_b"):(root/"mods"/n).mkdir(parents=True);(root/"mods"/n/"mod.json").write_text("{}","utf-8")
            with patch.object(service,"DATA",root),patch.object(service,"settings",return_value=stored),                  patch.object(service,"mods_dir",return_value=root/"mods"),                  patch.object(service,"prepare",side_effect=AssertionError("no prepare")):
                service.execute_action("selection-save",{"asset":["edit_a","gone"],"assetOff":["swap_b"],"charactersOff":["101010"],"language":"ja","noFade":False,"closeOnStart":True})
            saved=json.loads((root/"settings.json").read_text("utf-8"))
            self.assertEqual((saved["asset"],saved["assetOff"],saved["charactersOff"]),(["edit_a"],["swap_b"],["101010"]))
            self.assertEqual((saved["language"],saved["noFade"],saved["closeOnStart"]),("ja",False,True))
            self.assertFalse((root/"prepared.json").exists())


class CoreDiscoveryTests(unittest.TestCase):
    def test_a_core_0_5_with_the_camera_module_is_complete(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get("LUKGG_TEST_ROOT"))as work:
            local=Path(work)/"luk-mods/azur-promilia-jp"
            for name in ("core/config.json","core/system/mod-folder.js","core/game-files/build-game-files.js","mods/localization/mod.json","mods/camera/mod.json"):
                (local/name).parent.mkdir(parents=True,exist_ok=True);(local/name).write_text("{}")
            with patch.dict(os.environ,{"LOCALAPPDATA":work}),patch.object(service,"ROOT",Path(work)/"program"):
                self.assertEqual(service.core_home(),local)


class ParkedSelectionTests(unittest.TestCase):
    def test_removing_a_parked_entry_keeps_its_replacement_parked(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get("LUKGG_TEST_ROOT"))as work:
            root=Path(work);editor=root/"editor";mods=editor/"workspace/mods"
            for name in ("old","new"):(mods/name).mkdir(parents=True);(mods/name/"mod.json").write_text(json.dumps({"kind":"outfit-swap"}))
            (root/"data").mkdir();(root/"data/settings.json").write_text(json.dumps({"asset":["other"],"assetOff":["old"],"charactersOff":["107002"]}))
            library_items.Library(root,editor).remove("asset","old",replacement="new",enable=True)
            saved=json.loads((root/"data/settings.json").read_text("utf-8"))
            self.assertEqual((saved["asset"],saved["assetOff"]),(["other"],["new"]))

    def test_replaying_an_interrupted_parked_removal_keeps_it_parked(self):
        # Codex review: the journaled place decides, so a replay cannot move the replacement to "on"
        with tempfile.TemporaryDirectory(dir=os.environ.get("LUKGG_TEST_ROOT"))as work:
            root=Path(work);editor=root/"editor";mods=editor/"workspace/mods"
            for name in ("old","new"):(mods/name).mkdir(parents=True);(mods/name/"mod.json").write_text(json.dumps({"kind":"outfit-swap"}))
            (root/"data").mkdir();(root/"data/settings.json").write_text(json.dumps({"asset":["other"],"assetOff":["old"]}))
            library=library_items.Library(root,editor);library.remove("asset","old",replacement="new",enable=True)
            record=next((root/"data/removed").glob("*/record.json"));data=json.loads(record.read_text("utf-8"))
            record.write_text(json.dumps({**data,"state":"pending"}),"utf-8")  # interrupted before "done"
            library.recover()
            saved=json.loads((root/"data/settings.json").read_text("utf-8"))
            self.assertEqual((saved["asset"],saved["assetOff"]),(["other"],["new"]))

    def test_removing_an_enabled_entry_still_enables_its_replacement(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get("LUKGG_TEST_ROOT"))as work:
            root=Path(work);editor=root/"editor";mods=editor/"workspace/mods"
            for name in ("old","new"):(mods/name).mkdir(parents=True);(mods/name/"mod.json").write_text(json.dumps({"kind":"outfit-swap"}))
            (root/"data").mkdir();(root/"data/settings.json").write_text(json.dumps({"asset":["old"],"assetOff":[]}))
            library_items.Library(root,editor).remove("asset","old",replacement="new")
            saved=json.loads((root/"data/settings.json").read_text("utf-8"))
            self.assertEqual((saved["asset"],saved["assetOff"]),(["new"],[]))


if __name__=="__main__":
    unittest.main()
