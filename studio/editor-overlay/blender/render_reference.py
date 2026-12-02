"""Render complete outfit references in a clean scene, without importing morph tools."""
import json,math,sys
from pathlib import Path
import bpy
import numpy as np
from mathutils import Vector

request=Path(sys.argv[sys.argv.index('--')+1]);job=json.loads(request.read_text('utf-8'))
bpy.ops.object.select_all(action='SELECT');bpy.ops.object.delete(use_global=False)
bpy.ops.import_scene.gltf(filepath=job['model'])
for coll in list(bpy.data.collections):
    if coll.name.startswith('glTF_not_exported'):
        for obj in list(coll.objects):bpy.data.objects.remove(obj,do_unlink=True)
        bpy.data.collections.remove(coll)
for arm in [o for o in bpy.data.objects if o.type=='ARMATURE']:arm.data.pose_position='REST'
bpy.context.view_layer.update();deps=bpy.context.evaluated_depsgraph_get()
meshes=[o for o in bpy.data.objects if o.type=='MESH'and len(o.data.polygons)and not o.hide_render]
if not meshes:raise ValueError('No outfit geometry to render')
corners=[o.evaluated_get(deps).matrix_world@Vector(c)for o in meshes for c in o.evaluated_get(deps).bound_box]
lo=Vector([min(c[i]for c in corners)for i in range(3)]);hi=Vector([max(c[i]for c in corners)for i in range(3)])
center=(lo+hi)/2;size=hi-lo
scene=bpy.context.scene;scene.render.engine='BLENDER_WORKBENCH';scene.render.resolution_x=720;scene.render.resolution_y=960;scene.render.resolution_percentage=100
scene.render.image_settings.file_format='PNG';scene.render.image_settings.color_mode='RGBA';scene.render.film_transparent=True
scene.view_settings.view_transform='Standard';scene.display.shading.light='STUDIO';scene.display.shading.color_type='TEXTURE'
scene.display.shading.show_shadows=True;scene.display.shading.show_cavity=True;scene.display.shading.cavity_type='BOTH'
scene.display.shading.curvature_ridge_factor=1.1;scene.display.shading.curvature_valley_factor=.8
scene.display.shading.show_specular_highlight=False;scene.display.render_aa='16'
cam_data=bpy.data.cameras.new('Reference camera');cam_data.type='ORTHO'
# Horizontal arms/headwear need to fit too; height-only framing clipped wide outfits.
cam_data.ortho_scale=max(float(size.z),float(size.x)/(720/960))*1.14
cam=bpy.data.objects.new('Reference camera',cam_data);scene.collection.objects.link(cam);scene.camera=cam
views={}
for view,direction in [('front',-1),('back',1)]:
    cam.location=(center.x,center.y+direction*max(5,float(size.y)*3),center.z)
    cam.rotation_euler=(center-cam.location).to_track_quat('-Z','Y').to_euler()
    scene.render.filepath=job[view];bpy.ops.render.render(write_still=True)
    # Invisible shader/helper geometry can inflate mesh bounds. Fit the actual
    # rendered silhouette, retaining every pixel rather than cropping the PNG.
    for attempt in range(2):
        image=bpy.data.images.load(job[view],check_existing=False)
        pixels=np.empty(720*960*4,dtype=np.float32);image.pixels.foreach_get(pixels)
        yy,xx=np.nonzero(pixels.reshape(960,720,4)[:,:,3]>.025);bpy.data.images.remove(image)
        if not len(xx):raise ValueError('The reference render is empty')
        bounds=(int(xx.min()),int(yy.min()),int(xx.max()+1),int(yy.max()+1))
        dx=((bounds[0]+bounds[2])/2-360)/720*cam_data.ortho_scale*(720/960)
        dy=((bounds[1]+bounds[3])/2-480)/960*cam_data.ortho_scale
        bpy.context.view_layer.update();rotation=cam.matrix_world.to_3x3()
        cam.location+=rotation@Vector((dx,dy,0))
        scale=max((bounds[2]-bounds[0])/(720*.86),(bounds[3]-bounds[1])/(960*.88))
        if abs(scale-1)<.02 and abs(dx)<.01 and abs(dy)<.01:break
        cam_data.ortho_scale*=scale
        bpy.ops.render.render(write_still=True)
    views[view]={'scale':cam_data.ortho_scale,'silhouettePixels':bounds}
Path(job['proof']).write_text(json.dumps({'bounds':[list(lo),list(hi)],'scale':cam_data.ortho_scale,
                                         'views':views,'meshes':len(meshes),'size':[720,960],'morphToolsLoaded':'ap_mod_tools'in sys.modules}), 'utf-8')
print('REFERENCE_RENDER_OK '+job['variant'],flush=True)
