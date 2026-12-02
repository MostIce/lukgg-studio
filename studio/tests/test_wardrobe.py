"""Client-owned appearances, extra-only geometry, display names and preview routing."""
import json,os,sys,tempfile,unittest
import numpy as np
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0,os.environ['LUKGG_EDITOR_SOURCE'])
from ap_modding import library,launcher_api,studio_roster,studio_outfits,studio_packages,character_height
from ap_modding.modbuild import part_stem,VertexLayout,WEIGHT,INDEX,ModBuilder


class WardrobeTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=os.environ['STUDIO_TEST_ROOT']);self.root=Path(self.temp.name)
    def tearDown(self):self.temp.cleanup()

    def test_compressed_weights_roundtrip_preserves_indices_and_untouched_rows(self):
        for fmt,maximum in ((2,255),(4,65535),(0,1)):
            width=1 if fmt==2 else 2 if fmt==4 else 4
            channels=[{'stream':0,'offset':0,'format':0,'dimension':0}for _ in range(14)]
            channels[WEIGHT]={'stream':0,'offset':0,'format':fmt,'dimension':4}
            channels[INDEX]={'stream':0,'offset':width*4,'format':8,'dimension':4}
            layout=VertexLayout({'m_VertexCount':3,'m_Channels':channels})
            buf=bytearray(layout.total);indices=layout.view(buf,INDEX)
            indices[:]=[[0,1,2,3],[10,20,30,40],[100,101,102,103]]
            original_indices=indices.copy()
            values=np.array([[1,0,0,0],[.1,.2,.3,.4],[.25,.25,.25,.25]])
            layout.set_weights(buf,values);before=bytes(buf)
            np.testing.assert_allclose(layout.weights(buf),values,atol=1/maximum if fmt else 1e-7)
            layout.set_weights(buf,np.array([[.05,.15,.25,.55]]),np.array([1]))
            np.testing.assert_array_equal(indices,original_indices)
            stride=layout.stride[0]
            self.assertEqual(buf[:stride],before[:stride]);self.assertEqual(buf[2*stride:],before[2*stride:])
            np.testing.assert_allclose(layout.weights(buf)[1],[.05,.15,.25,.55],atol=1/maximum if fmt else 1e-7)
            if fmt:self.assertTrue((layout.view(buf,WEIGHT).astype(np.int64).sum(axis=1)==maximum).all())
            with self.assertRaises(ValueError):layout.set_weights(buf,np.full((3,4),np.nan))

    def test_extra_only_parts_are_discovered_and_normalized_once(self):
        extra='Assets/ResourcesAssets/Character/Part/ast_1_04_cloth_079_extra.asset'
        def lookup(path):
            if path!=extra:raise KeyError(path)
            return object()
        catalog=SimpleNamespace(by_path=lookup)
        self.assertEqual(library._part_paths(catalog,['04_cloth_079']),[extra])
        self.assertEqual(part_stem(extra),'Assets/ResourcesAssets/Character/Part/ast_1_04_cloth_079')
        self.assertEqual(part_stem(extra.replace('_extra.asset','_lod0.asset')),part_stem(extra))
        with self.assertRaises(ValueError):part_stem('arbitrary.asset')

    def test_display_name_changes_preserve_existing_reference_paths(self):
        folder=self.root/'Shal (109002)';folder.mkdir()
        (folder/'shal_04_cloth_090.blend').write_bytes(b'untouched saved model')
        row={'id':'109002','name':'Shalle','body':'04','skin':'04_cloth_090','parts':['04_cloth_090','04_head_032'],
             'model_id':'109002','editable':True}
        entry=studio_roster.library_entry(row,self.root)
        self.assertEqual(entry.folder,folder.name);self.assertEqual(entry.slug(),'shal')
        self.assertEqual(entry.name,'Shalle')
        self.assertEqual((folder/'shal_04_cloth_090.blend').read_bytes(),b'untouched saved model')

    def swap(self):
        return {'id':'107002','name':'Metsa','source_prefab':'Assets/ResourcesAssets/Character/Prefab/pre_1_05_107002.prefab',
                'target_prefab':'Assets/ResourcesAssets/Character/Prefab/pre_1_05_107004_t1.prefab',
                'source_skin':'05_cloth_014','target_skin':'05_cloth_019','source_variant':'pre_1_05_107002',
                'target_variant':'pre_1_05_107004_t1','source_name':'Default outfit','target_name':'Standard pajamas',
                'source_part_asset':'Assets/ResourcesAssets/Character/Part/ast_1_05_cloth_014_lod0.asset'}

    def test_dorm_model_id_can_differ_from_owner_and_package_roundtrip_keeps_it(self):
        swap=self.swap();mods=self.root/'mods'
        with patch.object(studio_outfits,'discover',return_value={'options':[swap],'appearances':[{'id':'107002','kind':'default','variant':swap['source_variant']}]}):
            first=studio_outfits.make_mod(None,'107002','05_cloth_019',mods)
            second=studio_outfits.make_mod(None,'107002','05_cloth_019',mods)
        self.assertEqual(first['folder'],second['folder']);self.assertTrue(second['already_exists'])
        folder=Path(first['folder']);studio_packages.validate_mod(folder)
        archive=self.root/'Metsa.azmod';studio_packages.export_package(folder,archive)
        restored=Path(studio_packages.import_package(archive,self.root/'imported')['folder'])
        mod=json.loads((restored/'mod.json').read_text())
        self.assertEqual(mod['outfit_swaps'][0]['target_prefab'],swap['target_prefab'])

    def test_swap_rejects_unowned_target_even_if_body_matches(self):
        valid=self.swap();forged={**valid,'target_prefab':'Assets/ResourcesAssets/Character/Prefab/pre_1_05_112004_t1.prefab'}
        with patch.object(studio_outfits,'discover',return_value={'options':[valid]}), \
             patch.object(studio_outfits.Manifest,'load',return_value=object()), \
             patch.object(studio_outfits,'current_manifest',return_value=self.root/'manifest.bytes'), \
             patch.object(studio_outfits,'original_path',side_effect=lambda game,path:path):
            with self.assertRaisesRegex(ValueError,'unavailable, stale, or duplicated'):
                studio_outfits.contribute(SimpleNamespace(install=None),[forged])

    def test_rigs_outside_morph_profiles_open_the_ordinary_preview(self):
        blend=self.root/'abby.blend';blend.write_bytes(b'fake fixture, no Blender is run')
        listed={'id':'107003','name':'Abby','skin':'02_cloth_003','file':str(blend),'editable':False,
                'model_id':'107005','variant':'pre_1_02_107005_t1','outfit_name':'Standard pajamas'}
        with patch.object(launcher_api,'characters',return_value={'characters':[listed]}), \
             patch.object(library,'find_blender',return_value=Path('blender.exe')), \
             patch.object(launcher_api,'EDITS',self.root/'edits'), \
             patch('ap_modding.selection.DEFAULT_MODS',self.root/'mods'), \
             patch('subprocess.Popen')as start:
            launcher_api.edit(None,'107003','02_cloth_003',log=lambda _:None,variant=listed['variant'])
        command=start.call_args.args[0]
        self.assertTrue(command[command.index('--python')+1].endswith('ap_model_preview.py'))
        self.assertNotIn('ap_editor.py',command)

    def test_extra_height_metadata_is_bound_to_its_measured_prefab(self):
        row={'id':'109004','hero_id':'109002','skin':'04_cloth_079','body':'04','height':1.65,'prefab':
             'Assets/ResourcesAssets/Character/Prefab/pre_1_04_109004_t1.prefab','animation_ids':['109002','109004']}
        spec={'version':2,'character_id':'109004','skin':'04_cloth_079','height':1.8,'source_height':1.65,'prefab':row['prefab']}
        mod={'parts':['Assets/ResourcesAssets/Character/Part/ast_1_04_cloth_079_extra.asset'],'character_height':spec}
        with patch.object(character_height,'character_entry',return_value=row):
            checked=character_height.validate_height(mod)
            self.assertEqual(checked['animation_ids'],['109002','109004'])
            spec['prefab']='Assets/ResourcesAssets/Character/Prefab/pre_1_04_199014_t1.prefab'
            with self.assertRaisesRegex(ValueError,'measured appearance'):character_height.validate_height(mod)

    def test_shared_animation_proportions_are_not_applied_twice(self):
        from ap_modding.proportions import normalized_proportions
        values=normalized_proportions({'leg_size':1.05})
        a=SimpleNamespace(dir=Path('world'),mod={},spec={'character_id':'109002','scale':1.1,'proportions':values})
        b=SimpleNamespace(dir=Path('dorm'),mod={},spec={'character_id':'109004','scale':1.12,'proportions':values,'animation_ids':['109002','109004']})
        owners={}
        with patch.object(character_height,'validate_height',side_effect=lambda mod:a.spec if mod is a.mod else b.spec):
            character_height.share_height(a,owners,lambda _:None)
            character_height.share_height(b,owners,lambda _:None)
        self.assertEqual(b.skip_animation_ids,{'109002'})


if __name__=='__main__':unittest.main(verbosity=2)
