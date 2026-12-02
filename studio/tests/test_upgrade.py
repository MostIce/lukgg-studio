"""Regression checks for the AP cache/index upgrade and restored custom features."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0,os.environ.get('LUKGG_EDITOR_SOURCE',str(Path(__file__).resolve().parents[2]/'Components/Editor/src')))
import numpy as np
from ap_modding import selection, studio_packages as packages
from ap_modding.indexer import indexed_packs, reconcile_index
from ap_modding.catalog import BundleRef
from ap_modding.installation import GameInstall
from ap_modding.character_height import character_entry, height_limits, validate_height
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from service import editor_component


class UpgradeTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=os.environ['STUDIO_TEST_ROOT'])
        self.root=Path(self.temp.name)

    def tearDown(self):self.temp.cleanup()

    def test_per_edit_cache_detects_body_fill_content_without_invalidating_another_edit(self):
        first=self.root/'first';second=self.root/'second'
        first.mkdir();second.mkdir()
        for folder in (first,second):(folder/'fill.npz').write_bytes(b'one')
        mod={'parts':[],'edits':[],'body_repairs':[{'file':'fill.npz'}]}
        a=SimpleNamespace(dir=first,mod=mod);b=SimpleNamespace(dir=second,mod=mod)
        before=(selection._model_source_key(a),selection._model_source_key(b))
        (first/'fill.npz').write_bytes(b'two')
        self.assertNotEqual(before[0],selection._model_source_key(a))
        self.assertEqual(before[1],selection._model_source_key(b))

    def test_per_edit_cache_also_tracks_encryption_metadata(self):
        metadata=self.root/'global-metadata.dat';metadata.write_bytes(b'first key')
        builder=SimpleNamespace(mod={'parts':[],'edits':[]},dir=self.root,
            loader=SimpleNamespace(install=SimpleNamespace(metadata_path=metadata)))
        before=selection._model_source_key(builder)
        metadata.write_bytes(b'changed key')
        self.assertNotEqual(before,selection._model_source_key(builder))

    def test_shared_bundle_groups_do_not_include_unrelated_characters(self):
        built=[('a',{1:b'a'}),('b',{1:b'b',2:b'b'}),('c',{3:b'c'}),('d',{2:b'd'})]
        self.assertEqual(selection._bundle_groups(built),[[2],[0,1,3]])

    def test_model_cache_invalidates_when_original_bundle_changes(self):
        game=GameInstall(self.root/'game')
        pack=game.data_dir/'StreamingAssets/.res/default_package/pack.r'
        pack.parent.mkdir(parents=True);pack.write_bytes(b'xORIGINALy')
        ref=BundleRef('buildin','pack.r',1,8);slot=self.root/'cache'
        selection._save_model_cache(game,slot,'key',{ref:b'rebuilt'})
        self.assertEqual(selection._load_model_cache(game,slot,'key'),{ref:b'rebuilt'})
        pack.write_bytes(b'xUPDATED!y')
        self.assertIsNone(selection._load_model_cache(game,slot,'key'))

    def test_incremental_index_migrates_legacy_and_drops_changed_or_retired_packs(self):
        def record(name,offset,size,signature=None):
            value={'src':'cache','pack':name+'.r','offset':offset,'size':size}
            if signature:value.update(pack_size=signature[0],pack_crc=signature[1])
            return value
        path=self.root/'index.jsonl'
        old=[record('legacy',0,10),record('legacy',10,20),record('changed',0,30,(30,111)),record('retired',0,40,(40,444))]
        path.write_text(''.join(json.dumps(r)+'\n' for r in old),'utf-8')
        current={'legacy':((30,123),frozenset({(0,10),(10,20)})),'changed':((30,222),frozenset({(0,30)}))}
        self.assertEqual(reconcile_index(path,current),{'legacy'})
        self.assertEqual(indexed_packs(path)['legacy']['signatures'],{(30,123)})
        unchanged=path.read_bytes();reconcile_index(path,current)
        self.assertEqual(path.read_bytes(),unchanged)

    def test_fill_package_roundtrip_keeps_geometry(self):
        from ap_modding.body_repair import PART,PROFILE
        folder=self.root/'Anais';folder.mkdir()
        np.savez_compressed(folder/'fill.npz',positions=np.zeros((3,3),np.float32),
            normals=np.ones((3,3),np.float32),tangents=np.ones((3,4),np.float32),uv=np.zeros((3,2),np.float32),
            triangles=np.array([[0,1,2]],np.int32),weights=np.ones((3,1),np.float32),names=np.array(['Hips']))
        mod={'format':4,'parts':[PART],'edits':[],'body_repairs':[{'profile':PROFILE,'part':PART,'mesh':'mesh_clothtrans','file':'fill.npz'}]}
        (folder/'mod.json').write_text(json.dumps(mod),'utf-8')
        archive=self.root/'Anais.azmod';packages.export_package(folder,archive)
        restored=Path(packages.import_package(archive,self.root/'imports')['folder'])
        self.assertEqual((restored/'fill.npz').read_bytes(),(folder/'fill.npz').read_bytes())
        self.assertEqual(packages.validate_mod(restored)[0]['body_repairs'],mod['body_repairs'])

    def test_height_range_metadata_is_explicit(self):
        row=character_entry('109002','04_cloth_018')
        mod={'format':4,'parts':['Assets/ResourcesAssets/Character/Part/ast_1_04_cloth_018_lod0.asset'],
             'edits':[{'part':'Assets/ResourcesAssets/Character/Part/ast_1_04_cloth_018_lod0.asset','mesh':'mesh_cloth','action':'shape'}]}
        for height in height_limits():
            mod['character_height']={'version':2,'character_id':'109002','skin':'04_cloth_018','height':height,'source_height':row['height']}
            self.assertAlmostEqual(validate_height(mod)['height'],height)
        mod['character_height']['height']=row['height']
        mod['character_height']['height']=100
        with self.assertRaises(ValueError):validate_height(mod)

    def test_component_selector_is_confined_and_default_preserves_legacy_runtime(self):
        self.assertEqual(editor_component(self.root),self.root/'Components/Editor')
        data=self.root/'data';data.mkdir()
        (data/'components.json').write_text(json.dumps({'editorVersion':'../../elsewhere'}),'utf-8')
        with self.assertRaises(RuntimeError):editor_component(self.root)
        version=self.root/'Components/EditorVersions/tested';version.mkdir(parents=True)
        (version/'component.json').write_text('{}','utf-8')
        (data/'components.json').write_text(json.dumps({'editorVersion':'tested'}),'utf-8')
        self.assertEqual(editor_component(self.root),version)


if __name__=='__main__':unittest.main(verbosity=2)
