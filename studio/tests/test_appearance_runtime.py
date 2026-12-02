"""Appearance configuration must stay consistent without copying combat data."""
import os,struct,sys,unittest
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0,os.environ['LUKGG_EDITOR_SOURCE'])
from ap_modding import studio_appearance_runtime as runtime


def fixture():
    names=['id','model','animatorConfig','animBakeConfig','modelScale','attackSkill','walkSpeed']
    rows=[{'id':100+i,'model':'Character/Prefab/'+x+'.prefab','animatorConfig':x+' clips','animBakeConfig':x+' bake','modelScale':'1|1|1','attackSkill':1000+i,'walkSpeed':3+i}for i,x in enumerate(('A','B','C'))]
    data=b''.join(struct.pack('<7I',*(100*(i+1)+j for j in range(7)))for i in range(3))
    return SimpleNamespace(data=data,rows=lambda table:rows,_layout=lambda table:([[],['int']*7,names],3,28,0))


def choice(a,b,cid):return {'id':cid,'source_prefab':'Assets/ResourcesAssets/Character/Prefab/'+a+'.prefab','target_prefab':'Assets/ResourcesAssets/Character/Prefab/'+b+'.prefab'}


class AppearanceRuntimeTests(unittest.TestCase):
    def test_native_model_animation_bake_and_scale_follow_donor_while_stats_stay_original(self):
        tables=fixture();plans=runtime.plan_units(tables,[choice('A','B','source')]);result=runtime.patch_units(tables,plans)
        a=struct.unpack_from('<7I',result,0);b=struct.unpack_from('<7I',tables.data,28)
        self.assertEqual(a[1:5],b[1:5]);self.assertEqual(a[0],100);self.assertEqual(a[5:],(105,106))
        self.assertEqual(result[28:],tables.data[28:])

    def test_two_character_swaps_read_the_original_snapshot_without_cascading(self):
        tables=fixture();plans=runtime.plan_units(tables,[choice('A','B','A'),choice('B','C','B')]);result=runtime.patch_units(tables,plans)
        self.assertEqual(struct.unpack_from('<I',result,4)[0],201)
        self.assertEqual(struct.unpack_from('<I',result,32)[0],301)

    def test_missing_exact_unit_is_an_explicit_fallback_and_cannot_copy_a_different_model(self):
        tables=fixture();plans=runtime.plan_units(tables,[choice('A','Missing','A')]);self.assertFalse(plans[0]['direct'])
        self.assertEqual(runtime.patch_units(tables,plans),tables.data)

    def test_fallback_replacements_are_reported_as_limited_and_direct_ones_are_not(self):
        tables=fixture();plans=runtime.plan_units(tables,[choice('A','B','A'),choice('B','Missing','B')])
        lines=runtime.limitations(plans)
        self.assertEqual(len(lines),1);self.assertIn('Limited replacement B',lines[0]);self.assertIn('unsupported',lines[0])

    def test_gameplay_field_or_conflicting_slot_is_rejected(self):
        tables=fixture();plans=runtime.plan_units(tables,[choice('A','B','A')]);plans[0]['fields'].append('attackSkill')
        with self.assertRaisesRegex(ValueError,'gameplay field'):runtime.patch_units(tables,plans)
        plans=runtime.plan_units(tables,[choice('A','B','A'),choice('A','C','Other')])
        with self.assertRaisesRegex(ValueError,'same unit slot'):runtime.patch_units(tables,plans)

    def test_ui_timeline_pairs_preserve_relative_roles_for_replacement_face_tracks(self):
        tables=fixture();unit=tables.rows('unit');clothes=[{'unitId':100,'uiperform':'Timeline/UI/Hero/Source'},{'unitId':101,'uiperform':'Timeline/UI/Hero/Target'}]
        original=tables.rows;tables.rows=lambda table:clothes if table=='hero_clothing'else original(table)
        paths={folder:['Assets/ResourcesAssets/Timeline/UI/Hero/'+folder+'/'+name for name in('pose.prefab','ClipExposed.json')]for folder in('Source','Target')}
        loader=SimpleNamespace(catalog=SimpleNamespace(search=lambda query,limit:paths.get(query.split('/')[-2],[])))
        choices=[choice('A','B','A')];pairs=runtime.ui_pairs(loader,choices,tables,runtime.plan_units(tables,choices))
        self.assertEqual(len(pairs),2);self.assertTrue(all('/Source/'in a and'/Target/'in b for a,b in pairs))
