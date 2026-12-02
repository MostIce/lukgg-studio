"""Archived removal, same-slot wardrobe changes and background reference state."""
import json,os,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
sys.path.insert(0,os.environ['LUKGG_EDITOR_SOURCE'])
import service,preview_jobs
from library_items import Library,hashes,read,write
from ap_modding import studio_previews,studio_outfits,selection
from PIL import Image,ImageDraw


class LibraryPreviewTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=os.environ['STUDIO_TEST_ROOT']);self.root=Path(self.temp.name)
        self.editor=self.root/'editor';self.library=Library(self.root,self.editor)
    def tearDown(self):self.temp.cleanup()
    def item(self,name,kind='asset'):
        folder=self.library.folder(kind)/name;folder.mkdir(parents=True)
        (folder/'mod.json').write_bytes(b'{"format":4}');(folder/'shape.bin').write_bytes(bytes(range(256)))
        return folder

    def test_remove_archives_edit_with_its_project_and_keeps_unrelated_profile_choices(self):
        folder=self.item('Edit');before=hashes(folder);project=self.editor/'workspace/edits/Edit.blend'
        project.parent.mkdir(parents=True);project.write_bytes(b'user project')
        other=self.editor/'workspace/edits/Other.blend';other.write_bytes(b'other project')
        write(self.root/'data/settings.json',{'asset':['Edit','Other'],'native':['Native'],'noFade':True})
        write(self.root/'data/profiles/Friends.json',{'asset':['Edit','Other'],'native':['Native']})
        removed=self.library.remove('asset','Edit')
        self.assertFalse(folder.exists());self.assertFalse(project.exists());self.assertEqual(other.read_bytes(),b'other project')
        self.assertEqual((Path(removed['folder'])/'projects/Edit.blend').read_bytes(),b'user project')
        self.assertEqual(read(self.root/'data/settings.json')['asset'],['Other'])
        self.assertEqual(read(self.root/'data/profiles/Friends.json')['native'],['Native'])
        self.assertEqual(hashes(Path(removed['folder'])/'item'),before)
        record=read(Path(removed['folder'])/'record.json')
        self.assertEqual((record['name'],record['kind'],record['projects']),('Edit','asset',['Edit.blend']))
        self.assertFalse(hasattr(self.library,'restore')or hasattr(self.library,'list_removed'))

    def test_native_removal_does_not_touch_asset_choices_and_keeps_archive(self):
        self.item('Native','native');write(self.root/'data/settings.json',{'asset':['Edit'],'native':['Native']})
        removed=self.library.remove('native','Native');self.item('Native','native')
        self.assertTrue((Path(removed['folder'])/'item/shape.bin').exists())
        self.assertEqual(read(self.root/'data/settings.json')['asset'],['Edit'])

    def test_invalid_paths_cannot_remove_outside_library(self):
        for name in('..','../Other','a/b','a\\b','C:Other',''):
            with self.assertRaises(ValueError):self.library.remove('asset',name)
        with self.assertRaises(ValueError):self.library.remove('unknown','Example')
        self.item('Edit')
        with self.assertRaises(ValueError):self.library.remove('asset','Edit',key='../outside')

    def test_update_archives_only_same_original_slot_and_rewrites_profile(self):
        old=self.item('Old');self.item('New');swap={'id':'107003','source_variant':'AbbyDefault'}
        write(old/'mod.json',{'kind':'character-swap','outfit_swaps':[swap]})
        write(self.root/'data/settings.json',{'asset':['Old','Shalle'],'native':[]})
        write(self.root/'data/profiles/Friends.json',{'asset':['Old','Shalle']})
        request={'id':'107003','source_variant':'AbbyDefault','target_id':'104001','variant':'ChiyoPajamas','skin':'06_cloth_009','replace_name':'Old'}
        with patch.object(service,'ROOT',self.root),patch.object(service,'EDITOR',self.editor), \
             patch.object(studio_outfits,'discover',return_value={}),patch.object(studio_outfits,'resolve_choice',return_value=swap), \
             patch.object(studio_outfits,'make_mod',return_value={'name':'New','folder':str(self.library.folder('asset')/'New')}):
            result=service.create_outfit(None,request)
        self.assertEqual(result['enableName'],'New');self.assertFalse(old.exists())
        self.assertEqual(read(self.root/'data/settings.json')['asset'],['Shalle','New'])
        self.assertEqual(read(self.root/'data/profiles/Friends.json')['asset'],['Shalle','New'])
        self.assertEqual([read(p)['name']for p in(self.root/'data/removed').glob('*/record.json')],['Old'])

    def test_update_rejects_unrelated_library_entry_before_creating_anything(self):
        old=self.item('Old');write(old/'mod.json',{'outfit_swaps':[{'id':'Different'}]})
        with patch.object(service,'ROOT',self.root),patch.object(service,'EDITOR',self.editor), \
             patch.object(studio_outfits,'discover',return_value={}),patch.object(studio_outfits,'resolve_choice',return_value={'id':'Different','source_variant':'Different'}), \
             patch.object(studio_outfits,'make_mod')as create:
            with self.assertRaisesRegex(ValueError,'different character'):service.create_outfit(None,{'id':'Abby','source_variant':'Original','replace_name':'Old'})
            create.assert_not_called()
        self.assertTrue(old.exists())

    def test_reference_status_reads_only_job_state_and_worker_lock_is_exclusive(self):
        path=self.editor/'workspace/launcher/preview-job.json'
        write(path,{'pid':123,'phase':'rendering','completed':7,'total':57,'entries':[]})
        with patch.object(service,'EDITOR',self.editor),patch.object(service,'process_alive',return_value=True), \
             patch.object(service,'install',side_effect=AssertionError('No resource discovery for polling')):
            self.assertEqual(service.execute('preview-status',{})['completed'],7)
        self.assertEqual(preview_jobs.snapshot(self.editor,lambda pid:False)['phase'],'interrupted')
        with preview_jobs.worker_lock(self.editor/'workspace')as first:
            self.assertTrue(first)
            with preview_jobs.worker_lock(self.editor/'workspace')as second:self.assertFalse(second)
        with preview_jobs.worker_lock(self.editor/'workspace')as again:self.assertTrue(again)

    def test_verified_image_framing_and_workspace_boundary(self):
        image=Image.new('RGBA',(720,960));ImageDraw.Draw(image).rectangle((90,60,630,900),fill='white')
        file=self.root/'front.png';image.save(file);self.assertEqual(studio_previews.checked_image(file)['bounds'],(90,60,631,901))
        ImageDraw.Draw(image).point((0,500),fill='white');image.save(file)
        with self.assertRaisesRegex(ValueError,'clipped'):studio_previews.checked_image(file)
        with self.assertRaisesRegex(ValueError,'leaves'):studio_previews.image_entries({'x':{'front':'../outside.png','back':'back.png'}},self.root)

    def test_existing_reference_worker_is_reused_without_spawning(self):
        write(self.editor/'workspace/launcher/preview-job.json',{'pid':123,'phase':'rendering','completed':7})
        with patch.object(preview_jobs.subprocess,'Popen')as spawn:
            self.assertEqual(preview_jobs.start(self.root,self.editor,lambda pid:True)['completed'],7)
            spawn.assert_not_called()


if __name__=='__main__':unittest.main()
