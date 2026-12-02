"""Measured replacement surfaces for gaps exposed by outfit removal."""

import os

import bpy
import numpy as np
from mathutils import Matrix


PROFILE = 'anais_016_waist'
PART = 'Assets/ResourcesAssets/Character/Part/ast_1_05_cloth_016_lod0.asset'
TARGET_MESH = 'mesh_clothtrans'
MARKER = 'ap_body_repair'
TOOLS = None
_busy = False


def profile_path():
    return os.path.join(TOOLS._height_src, 'ap_modding', 'data', 'body_repairs', 'anais_016.npz')


def can_create():
    # The measured profile is derived from game meshes and is not distributed with Studio's source.
    # Without it no new fill surface can be made; a fill already saved in an edit keeps working
    # (preview and export use that surface, never the profile).
    return os.path.isfile(profile_path())


def available(scene):
    return supported(scene) and (can_create() or repair_object() is not None)


def supported(scene):
    return (TOOLS is not None and scene.get('ap_height_character_id') == '112002'
            and scene.get('ap_height_skin') == '05_cloth_016'
            and any(o.get('ap_part') == PART and not o.get(MARKER) for o in TOOLS.game_meshes()))


def enabled(scene):
    return supported(scene) and scene.ap_fill_missing_body and (scene.ap_hide_skirt or scene.ap_remove_skirt)


def repair_object():
    return next((o for o in bpy.context.scene.objects if o.get(MARKER) == PROFILE), None)


def ensure(scene=None, refresh=True):
    global _busy
    scene = scene or bpy.context.scene
    if _busy:
        return repair_object()
    _busy = True
    created = False
    try:
        obj = repair_object()
        show = enabled(scene)
        if supported(scene) and scene.ap_fill_missing_body and obj is None and can_create():
            source = next(o for o in TOOLS.game_meshes() if o.get('ap_part') == PART and o.get('ap_mesh_name') == TARGET_MESH)
            with np.load(profile_path(), allow_pickle=False) as data:
                positions = data['positions'].astype(float)
                faces = data['triangles'].astype(int)
                uv = data['uv'].copy()
                names, weights = data['names'].tolist(), data['weights'].copy()
                rim_ids, rim_theta, angles = data['boundary_vertices'],data['boundary_theta'],data['angles']
                rows = int(data['rows'])
            arm = TOOLS.skeleton()
            inv = np.array(TOOLS.model_matrix(arm).inverted_safe())
            local = positions @ inv[:3, :3].T + inv[:3, 3]
            mesh = bpy.data.meshes.new('Anais missing waist surface')
            mesh.from_pydata(local.tolist(), [], faces.tolist())
            mesh.update()
            mesh.materials.append(source.data.materials[0])
            layer = mesh.uv_layers.new(name='UVMap')
            for loop in mesh.loops:
                layer.data[loop.index].uv = uv[loop.vertex_index]
            for polygon in mesh.polygons:
                polygon.use_smooth = True
            obj = bpy.data.objects.new('Anais - repaired waist', mesh)
            scene.collection.objects.link(obj)
            obj.parent = arm
            obj.matrix_parent_inverse = Matrix.Identity(4)
            obj.matrix_basis = Matrix.Identity(4)
            obj[MARKER] = PROFILE
            obj['ap_part'] = PART
            obj['ap_mesh_name'] = 'AP_body_fill_anais_016'
            obj['ap_vertex_count'] = len(positions)
            obj['ap_body_repair_revision'] = 1
            for j, name in enumerate(names):
                group = obj.vertex_groups.new(name=name)
                for i in np.nonzero(weights[:, j] > 1e-7)[0]:
                    group.add([int(i)], float(weights[i, j]), 'REPLACE')
            modifier = obj.modifiers.new('AP repaired body skin', 'ARMATURE')
            modifier.object = arm
            TOOLS.ensure_keys(obj)
            TOOLS._cache.pop(obj.name, None)
            TOOLS.weight_backup(obj)
            # Carry an existing edit's edge jiggle weights without repainting or
            # rebuilding any of its native meshes or custom bones.
            original_names, original_slots, original_weights = TOOLS.weight_backup(source)
            current_names=[g.name for g in source.vertex_groups]
            all_names=list(dict.fromkeys([*names,*current_names]))
            delta=np.zeros((len(rim_ids),len(all_names)))
            for row,vid in enumerate(rim_ids):
                for group in source.data.vertices[int(vid)].groups:
                    delta[row,all_names.index(current_names[group.group])]+=group.weight
                for slot,weight in zip(original_slots[int(vid)],original_weights[int(vid)]):
                    delta[row,all_names.index(original_names[int(slot)])]-=weight
            if np.abs(delta).max()>1e-7:
                correction=np.stack([np.interp(angles,rim_theta,delta[:,j],period=2*np.pi)for j in range(len(all_names))],axis=1)
                expanded=np.zeros((len(weights),len(all_names)))
                for j,name in enumerate(names):expanded[:,all_names.index(name)]=weights[:,j]
                base_z=positions[:len(angles),2]
                for row in range(rows):
                    start=row*len(angles);end=start+len(angles)
                    amount=np.clip((positions[start:end,2]-base_z)/.055,0,1)
                    amount=1-amount*amount*(3-2*amount)
                    expanded[start:end]+=correction*amount[:,None]
                expanded=np.maximum(expanded,0)
                expanded/=expanded.sum(axis=1,keepdims=True)
                for group in obj.vertex_groups:group.remove(list(range(len(weights))))
                for j,name in enumerate(all_names):
                    if not np.any(expanded[:,j]>1e-7):continue
                    group=obj.vertex_groups.get(name)or obj.vertex_groups.new(name=name)
                    group.remove(list(range(len(weights))))
                    for i in np.nonzero(expanded[:,j]>1e-7)[0]:group.add([int(i)],float(expanded[i,j]),'REPLACE')
            created = True
        if obj is not None:
            obj.hide_render = not show
            obj.hide_set(not show)
            obj.hide_select = True
            obj['ap_body_repair_enabled'] = bool(show)
    finally:
        _busy = False
    if created and refresh and scene.ap_ready:
        TOOLS.recompute()
    return obj


def draw_controls(layout, scene):
    if available(scene):
        layout.prop(scene, 'ap_fill_missing_body', text='Fill missing waist')


def preset(scene):
    return {'fill_missing_body': bool(scene.ap_fill_missing_body)} if supported(scene) else None


def apply_preset(scene, data):
    if supported(scene):
        scene.ap_fill_missing_body = bool((data.get('body_repair') or {}).get('fill_missing_body', True))


def export_patch(obj, depsgraph, out):
    scene = bpy.context.scene
    if not supported(scene) or not scene.ap_fill_missing_body:
        return None
    # Export the surface even if the skirt is still visible in this editor.
    # The launcher's global skirt-removal switch can then activate it later.
    hidden, hidden_render = obj.hide_get(), obj.hide_render
    try:
        obj.hide_set(False)
        obj.hide_render = False
        bpy.context.view_layer.update()
        return _export_visible(obj, bpy.context.evaluated_depsgraph_get(), out)
    finally:
        obj.hide_set(hidden)
        obj.hide_render = hidden_render


def _export_visible(obj, depsgraph, out):
    evaluated = obj.evaluated_get(depsgraph)
    mesh = evaluated.data
    n = len(mesh.vertices)
    if n != len(obj.data.vertices):
        raise ValueError('The waist repair topology changed; reopen the original editor model')
    co = np.empty(n*3)
    mesh.vertices.foreach_get('co', co)
    m = np.array(TOOLS.model_matrix(obj))
    points = co.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3]
    mesh.calc_loop_triangles()
    triangles = np.array([tuple(t.vertices) for t in mesh.loop_triangles], dtype=np.int32)
    normals = np.zeros_like(points)
    p = points[triangles]
    face_normals = np.cross(p[:,1]-p[:,0], p[:,2]-p[:,0])
    for i in range(3):
        np.add.at(normals, triangles[:, i], face_normals)
    # Average the two coincident rows at the UV seam.
    _, groups = np.unique(np.round(TOOLS.mesh_data(obj)['base'], 6), axis=0, return_inverse=True)
    summed = np.zeros((int(groups.max())+1, 3))
    np.add.at(summed, groups, normals)
    normals = summed[groups]
    normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-12)
    tangent = np.cross(np.tile([0.,0.,1.], (n,1)), normals)
    tangent /= np.maximum(np.linalg.norm(tangent, axis=1, keepdims=True), 1e-12)
    uv = np.empty((n,2), dtype=np.float32)
    for loop in obj.data.loops:
        uv[loop.vertex_index] = obj.data.uv_layers.active.data[loop.index].uv
    active=sorted({g.group for v in obj.data.vertices for g in v.groups if g.weight>1e-7})
    # A saved fill can retain weights painted onto an optional carrier even after
    # that jiggle zone is switched off. Collapse those columns to their real rest
    # parent; never export references to bones absent from the mod's jiggle list.
    arm=TOOLS.skeleton()
    enabled_bones={bone.name for zone,(_,sides,_) in TOOLS.ZONES.items()
                   if getattr(bpy.context.scene,'ap_jz_'+zone)
                   for side in sides for bone in TOOLS.zone_bones(arm,TOOLS.bone_name(zone,side))}
    carriers={}
    for group in active:
        name=obj.vertex_groups[group].name
        while name.startswith('AP_') and name not in enabled_bones:
            bone=arm.data.bones.get(name)
            if bone is None or bone.parent is None:
                raise ValueError('Body fill has a missing carrier: '+name)
            name=bone.parent.name
        carriers[group]=name
    names=sorted(set(carriers.values()))
    columns={group:names.index(name) for group,name in carriers.items()}
    weights=np.zeros((n,len(names)),dtype=np.float32)
    for v in obj.data.vertices:
        for g in v.groups:
            if g.group in columns:weights[v.index,columns[g.group]]+=g.weight
    weights/=np.maximum(weights.sum(axis=1,keepdims=True),1e-12)
    filename = 'body_repair_anais_016.npz'
    to_game = TOOLS.to_game
    np.savez_compressed(os.path.join(out, filename),
                        positions=to_game(points), triangles=triangles[:,::-1],
                        normals=to_game(normals), tangents=np.column_stack((to_game(tangent), -np.ones(n))).astype(np.float32),
                        uv=uv, names=np.array(names), weights=weights)
    return {'profile': PROFILE, 'part': PART, 'mesh': TARGET_MESH, 'file': filename,
            'vertices': n, 'triangles': len(triangles)}


def _changed(self, context):
    ensure(context.scene if context else self)


def register(tools):
    global TOOLS
    TOOLS = tools
    bpy.types.Scene.ap_fill_missing_body = bpy.props.BoolProperty(
        name='Fill missing waist', default=True, update=_changed,
        description='Restore the measured missing waist surface when Anais outfit 016 has its skirt hidden or removed',
    )


def unregister():
    del bpy.types.Scene.ap_fill_missing_body
