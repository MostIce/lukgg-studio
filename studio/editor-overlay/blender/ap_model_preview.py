"""Ordinary model viewing for rigs outside the body-morph editor's supported profiles."""
import argparse,sys
import bpy

parser=argparse.ArgumentParser();parser.add_argument('--title',default='Character preview')
args=parser.parse_known_args(sys.argv[sys.argv.index('--')+1:]if'--'in sys.argv else[])[0]

class LUKGG_PT_preview(bpy.types.Panel):
    bl_label='LUK.GG · Model preview';bl_space_type='VIEW_3D';bl_region_type='UI';bl_category='LUK.GG'
    def draw(self,context):
        layout=self.layout;layout.label(text=args.title)
        layout.label(text='Orbit, pan and zoom to inspect this outfit.')
        layout.label(text='Choose outfit swaps in the LUK.GG Outfits page.')
        layout.label(text='This rig is available as a model preview.')

bpy.utils.register_class(LUKGG_PT_preview)
for obj in bpy.context.scene.objects:
    if obj.type in ('ARMATURE','EMPTY'):obj.hide_set(True)
    obj.select_set(False)
bpy.context.view_layer.objects.active=None
for screen in bpy.data.screens:
    for area in screen.areas:
        if area.type=='VIEW_3D':
            area.spaces.active.show_region_ui=True
            # Keep the prepared textured Workbench view; material preview is not
            # supported by every render engine or background Blender session.
            area.spaces.active.shading.type='SOLID'
            area.spaces.active.shading.color_type='TEXTURE'
print('LUK.GG preview ready')
