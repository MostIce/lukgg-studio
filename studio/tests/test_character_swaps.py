"""Explicit cosmetic replacement identities, rig compatibility and costume names."""
import json,os,sys,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0,os.environ['LUKGG_EDITOR_SOURCE'])
from ap_modding import studio_outfits as outfits,studio_roster as roster,studio_packages as packages


class CharacterSwapTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(dir=os.environ['STUDIO_TEST_ROOT']);self.root=Path(self.tmp.name)
    def tearDown(self):self.tmp.cleanup()

    def model(self,cid,body,skin,name):
        variant=f'pre_1_{body}_{cid}';path=f'Assets/ResourcesAssets/Character/Prefab/{variant}.prefab'
        return {'id':cid,'name':name,'body':body,'skin':skin,'variant':variant,'prefab':path,'kind':'default',
                'outfit_name':'Default outfit','category':'Default','animated':True,
                'rig_paths':{key:'Global/'+key for key in roster.RIG_ANCHORS},
                'entity_template':{'entityType':0,'raceType':'1','layerIndex':0,'isSync':False},
                'part_assets':{skin:f'Assets/ResourcesAssets/Character/Part/ast_1_{skin}_lod0.asset'}}

    def test_real_pajama_titles_use_item_identity_instead_of_room_name(self):
        rows=[{'id':4000004,'icon':'UI/Icon/Item/tex_icon_item_pajamas_104001.png','name':'title','tag':'category'},
              {'id':10400101,'icon':'UI/Icon/Item/tex_icon_item_Home_Drom_104001.png','name':'room','tag':'roomtag'}]
        tables=SimpleNamespace(rows=lambda name:rows,text=lambda table,key:{'title':'Whispers of the Long Night','category':'Pajamas','room':'Chiyo: Moonview Palace'}.get(key,''))
        titles,label=roster.pajama_titles(tables)
        self.assertEqual(titles,{'104001':{'id':4000004,'name':'Whispers of the Long Night'}})
        self.assertEqual(label,'Pajamas')

    def test_character_swap_requires_same_core_paths_and_entity_template(self):
        source=self.model('109002','04','04_cloth_018','Shalle');target=self.model('104001','06','06_cloth_001','Minamoto Chiyo')
        self.assertTrue(outfits.compatible(source,target))
        target['rig_paths']['LeftArm']='AnotherRoot/LeftArm'
        self.assertFalse(outfits.compatible(source,target))
        target['rig_paths']['LeftArm']=source['rig_paths']['LeftArm'];target['entity_template']['entityType']=9
        self.assertFalse(outfits.compatible(source,target))

    def test_cross_body_replacement_package_roundtrip_and_duplicate_preservation(self):
        source=self.model('109002','04','04_cloth_018','Shalle');target=self.model('104001','06','06_cloth_001','Minamoto Chiyo')
        found={'options':[],'appearances':[source,target]}
        with patch.object(outfits,'discover',return_value=found):
            a=outfits.make_mod(None,source['id'],target['skin'],self.root,source['variant'],target['variant'],target['id'])
            b=outfits.make_mod(None,source['id'],target['skin'],self.root,source['variant'],target['variant'],target['id'])
        self.assertTrue(b['already_exists']);self.assertEqual(a['folder'],b['folder'])
        folder=Path(a['folder']);mod,_=packages.validate_mod(folder)
        self.assertEqual(mod['kind'],'character-swap');self.assertEqual(mod['outfit_swaps'][0]['target_id'],'104001')
        archive=self.root/'character.azmod';packages.export_package(folder,archive)
        restored=packages.import_package(archive,self.root/'imported')
        self.assertEqual(packages.validate_mod(Path(restored['folder']))[0]['outfit_swaps'],mod['outfit_swaps'])
        mod['kind']='outfit-swap';(folder/'mod.json').write_text(json.dumps(mod))
        with self.assertRaisesRegex(ValueError,'impersonate'):packages.validate_mod(folder)

    def test_forged_character_ownership_or_rig_cannot_resolve(self):
        source=self.model('109002','04','04_cloth_018','Shalle');target=self.model('104001','06','06_cloth_001','Minamoto Chiyo')
        choice=outfits.choice_for(source,target);found={'options':[],'appearances':[source,target]}
        self.assertEqual(outfits.resolve_choice(found,choice)['target_id'],'104001')
        self.assertIsNone(outfits.resolve_choice(found,{**choice,'target_id':'107003'}))
        target['animated']=False;self.assertIsNone(outfits.resolve_choice(found,choice))

    def test_reverse_and_cross_character_portraits_keep_exact_roles(self):
        prefix='Assets/Arts/UI/Icon/HeroHeadBig/tex_hero_head_big_'
        paths=[prefix+name+'.png'for name in('109002','109002_p1','104001','104001_p1')]
        texture=SimpleNamespace(tree=lambda:{'m_Width':256,'m_Height':256})
        loader=SimpleNamespace(catalog=SimpleNamespace(search=lambda query,limit:paths),objects_at=lambda path,kind:[texture])
        base='Assets/ResourcesAssets/Character/Prefab/pre_1_04_109002'
        reverse={'id':'109002','source_prefab':base+'_p1.prefab','target_prefab':base+'.prefab'}
        self.assertEqual(outfits.ui_art_pairs(loader,reverse),[(paths[1],paths[0])])
        cross={**reverse,'target_id':'104001','target_prefab':'Assets/ResourcesAssets/Character/Prefab/pre_1_06_104001_p1.prefab'}
        self.assertEqual(outfits.ui_art_pairs(loader,cross),[(paths[1],paths[3])])
        small=SimpleNamespace(tree=lambda:{'m_Width':128,'m_Height':256})
        loader.objects_at=lambda path,kind:[small if '104001'in path else texture]
        self.assertEqual(outfits.ui_art_pairs(loader,cross),[(paths[1],paths[3])])

    def test_all_art_roles_include_attunement_and_numbered_favor_images(self):
        roots=['Assets/ResourcesAssets/UI/Texture/HeroGrade/tex_hero_grade_{id}_bg_unlock.png',
               'Assets/ResourcesAssets/UI/Texture/HeroGrade/tex_hero_grade_{id}_illustration_01_lock.png',
               'Assets/Arts/UI/Icon/HeroFavorPlotPic/tex_icon_HeroFavorPlotPic_{id}01.png',
               'Assets/ResourcesAssets/UI/Texture/GachaHero/GachaHeroSR/tex_icon_hero_bgfull_{id}__z81.png',
               'Assets/Arts/UI/Icon/HeroPixelIcon/tex_icon_hero_{id}_Idle_1.png']
        paths=[p.format(id=cid)for p in roots for cid in('109002','104001')]
        texture=SimpleNamespace(tree=lambda:{'m_Width':256,'m_Height':256})
        loader=SimpleNamespace(catalog=SimpleNamespace(search=lambda query,limit:paths),objects_at=lambda path,kind:[texture])
        choice={'id':'109002','target_id':'104001','source_prefab':'pre_1_04_109002.prefab','target_prefab':'pre_1_06_104001.prefab'}
        self.assertEqual(len(outfits.ui_art_pairs(loader,choice)),5)

    def test_different_art_canvas_keeps_full_image_and_source_aspect(self):
        from PIL import Image
        image=Image.new('RGBA',(100,200),'red');fitted=outfits.fit_art(image,(256,256))
        self.assertEqual(fitted.size,(256,256));self.assertEqual(fitted.getchannel('A').getbbox(),(64,0,192,256))

    def test_packed_sprite_keeps_its_atlas_binding_instead_of_borrowing_another_texture(self):
        sprite=SimpleNamespace(type='Sprite',tree=lambda:{'m_RD':{'texture':{'m_PathID':0}},'m_SpriteAtlas':{'m_PathID':9}})
        bundle=SimpleNamespace(tree=lambda:{'m_Container':[('image.png',{'asset':{'m_PathID':1}})]})
        loader=SimpleNamespace(objects_at=lambda path,kind:[bundle]if kind=='AssetBundle'else[],
                               resolve=lambda owner,ptr:sprite if ptr['m_PathID']==1 else SimpleNamespace(type='SpriteAtlas'))
        self.assertIsNone(outfits.art_texture(loader,'image.png'))

    def test_shared_bundle_replacement_updates_typed_entries_without_duplicate_names(self):
        state={'m_Container':[(key,{'asset':{'m_FileID':0,'m_PathID':pid},'preloadIndex':pid,'preloadSize':1})
                              for key,pid in [('source',1),('source',2),('target',3),('target',4)]]}
        types={1:'Sprite',2:'Texture2D',3:'Sprite',4:'Texture2D'};ref=object()
        obj=SimpleNamespace(tree=lambda:state,sfile=object(),reader=SimpleNamespace(save_typetree=lambda tree:None))
        loader=SimpleNamespace(owner_of=lambda path:ref,objects_at=lambda path,kind:[obj],ref_of=lambda sf:ref,
                               resolve=lambda owner,ptr:SimpleNamespace(type=types[ptr['m_PathID']]))
        refs=set();remaps=[]
        with patch.object(outfits,'asset_record',side_effect=[100,200]), \
             patch.object(outfits,'bundle_index',return_value=0),patch.object(outfits,'asset_path_ids',return_value={1}):
            outfits._alias_asset(loader,None,'source','target',refs,remaps)
        self.assertEqual([value['asset']['m_PathID']for key,value in state['m_Container']if key=='source'],[3,4])
        self.assertEqual(len(state['m_Container']),4);self.assertEqual(remaps,[(100,200)])

    def test_timeline_alias_selects_requested_type_when_donor_also_exports_a_clip(self):
        state={'m_Container':[('source',{'asset':{'m_PathID':1}}),('target',{'asset':{'m_PathID':2}}),('target',{'asset':{'m_PathID':3}})]}
        types={1:'MonoBehaviour',2:'MonoBehaviour',3:'AnimationClip'};ref=object()
        obj=SimpleNamespace(tree=lambda:state,sfile=object(),reader=SimpleNamespace(save_typetree=lambda tree:None))
        loader=SimpleNamespace(owner_of=lambda path:ref,objects_at=lambda path,kind:[obj],ref_of=lambda sf:ref,
                               resolve=lambda owner,ptr:SimpleNamespace(type=types[ptr['m_PathID']]))
        with patch.object(outfits,'asset_record',side_effect=[100,200]),patch.object(outfits,'bundle_index',return_value=0),patch.object(outfits,'asset_path_ids',return_value={1}):
            outfits._alias_asset(loader,None,'source','target',set(),[])
        self.assertEqual([v['asset']['m_PathID']for k,v in state['m_Container']if k=='source'],[2])

    def test_packed_sprite_retains_original_name_and_uses_snapshot_donor_data(self):
        shared=object();state={'m_Name':'Original','m_RenderDataKey':'original'};donor={'m_Name':'Target','m_RenderDataKey':'target'}
        source_obj=SimpleNamespace(sfile=shared,reader=SimpleNamespace(path_id=1,save_typetree=lambda t:state.update(t)))
        target_obj=SimpleNamespace(sfile=shared,reader=SimpleNamespace(path_id=2))
        snapshots={(id(shared),1):dict(state),(id(shared),2):dict(donor)}
        loader=SimpleNamespace(ref_of=lambda sf:'bundle');refs=set()
        with patch.object(outfits,'art_sprites',side_effect=[[source_obj],[target_obj]]):
            self.assertTrue(outfits.replace_packed_art(loader,'source','target',refs,snapshots))
        self.assertEqual(state,{'m_Name':'Original','m_RenderDataKey':'target'});self.assertEqual(refs,{'bundle'})


if __name__=='__main__':unittest.main()
