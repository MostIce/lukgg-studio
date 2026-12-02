"""Append exported replacement body surfaces to the original game mesh streams."""
from __future__ import annotations

import copy
import zlib
from pathlib import Path

import numpy as np

PART = 'Assets/ResourcesAssets/Character/Part/ast_1_05_cloth_016_lod0.asset'
PROFILE = 'anais_016_waist'


def load_patch(builder, entry):
    if entry.get('profile') != PROFILE or entry.get('part') != PART or entry.get('mesh') != 'mesh_clothtrans':
        raise ValueError('Unknown body repair profile')
    if PART not in builder.mod.get('parts', []):
        raise ValueError('Body repair does not match this outfit')
    path = (builder.dir / entry['file']).resolve()
    if not path.is_relative_to(builder.dir.resolve()):
        raise ValueError('Body repair file is outside this mod')
    with np.load(path, allow_pickle=False) as archive:
        if set(archive.files) != {'positions','normals','tangents','uv','triangles','weights','names'}:
            raise ValueError('Unexpected body repair fields')
        data = {k: archive[k] for k in archive.files}
    for key in ('positions','normals','tangents','uv','weights'):
        if data[key].dtype.kind != 'f':
            raise ValueError('Body repair vertex data must be floating point')
    if data['names'].ndim != 1 or data['names'].dtype.kind not in 'US' or not 1 <= len(data['names']) <= 64 or len(set(data['names'].tolist())) != len(data['names']):
        raise ValueError('Invalid body repair carrier names')
    n = len(data['positions'])
    if not 3 <= n <= 5000 or data['positions'].shape != (n,3):
        raise ValueError('Invalid body repair positions')
    if data['normals'].shape != (n,3) or data['tangents'].shape != (n,4) or data['uv'].shape != (n,2):
        raise ValueError('Invalid body repair vertex data')
    faces = data['triangles']
    if faces.ndim != 2 or faces.shape[1] != 3 or not 1 <= len(faces) <= 10000 or not np.issubdtype(faces.dtype, np.integer):
        raise ValueError('Invalid body repair triangles')
    if faces.min()<0 or faces.max()>=n:
        raise ValueError('Body repair triangle index is out of range')
    if data['weights'].shape != (n,len(data['names'])) or data['weights'].min() < 0:
        raise ValueError('Invalid body repair skin weights')
    allowed = {'Hips', 'LowerBack', 'Spine', 'Spine1'}
    allowed|={side+bone for side in ('Left','Right')for bone in
              ('FrontUpLegAssist','BackUpLegAssist','SideUpLegAssist','UpLegAdjust')}
    allowed|={str(b['bone'])for b in builder.mod.get('jiggle',[]) if 'bone'in b}
    if not set(data['names'].tolist()) <= allowed:
        raise ValueError('Body repair contains unsupported carriers')
    for key in ('positions','normals','tangents','uv','weights'):
        if not np.isfinite(data[key]).all():
            raise ValueError('Body repair contains nonfinite values')
    if not np.allclose(data['weights'].sum(axis=1),1,atol=1e-5):
        raise ValueError('Body repair skin weights are not normalized')
    return data


def append_mesh(builder, mesh, bones, data, prototype):
    from ap_modding.modbuild import (VertexLayout, POSITION, NORMAL, TANGENT, WEIGHT, INDEX,
                                    index_buffer, as_vec, mat_to)
    tree = builder.tree(mesh)
    if len(tree['m_SubMeshes']) != 1 or tree['m_SubMeshes'][0]['topology'] != 0:
        raise ValueError('The body repair target has an unexpected submesh layout')
    layout = VertexLayout(tree['m_VertexData'])
    if not layout.has(WEIGHT) or not layout.has(INDEX) or not layout.has(4):
        raise ValueError('The body repair target is missing skin or UV channels')
    old_n = layout.n
    added = len(data['positions'])
    source = bytearray(tree['m_VertexData']['m_DataSize'])
    # Repack each interleaved stream; Unity aligns each stream to 16 bytes.
    vd = copy.deepcopy(tree['m_VertexData'])
    vd['m_VertexCount'] = old_n + added
    expanded = VertexLayout(vd)
    buf = bytearray(expanded.total)
    for stream, stride in layout.stride.items():
        old_at, new_at = layout.stream_offset[stream], expanded.stream_offset[stream]
        buf[new_at:new_at+old_n*stride] = source[old_at:old_at+old_n*stride]
        # Copy a native skin vertex's remaining attributes (color, secondary UVs).
        template = source[old_at+prototype*stride:old_at+(prototype+1)*stride]
        for j in range(added):
            at = new_at+(old_n+j)*stride
            buf[at:at+stride] = template
    for channel, values in ((POSITION,data['positions']),(NORMAL,data['normals']),
                            (TANGENT,data['tangents']),(4,data['uv'])):
        if expanded.has(channel):
            view = expanded.view(buf,channel)
            view[old_n:,:values.shape[1]] = values.astype(view.dtype)

    worlds = builder.bone_world(bones)
    by_name = {b['boneName']: b for b in bones}
    path_hashes = {b['boneName']: zlib.crc32(builder.bone_path(bones,b['boneHash']).encode()) for b in bones}
    slots = {int(h)&0xffffffff:j for j,h in enumerate(tree['m_BoneNameHashes'])}
    mapped = []
    for original_name in data['names']:
        name = str(original_name)
        while name not in by_name:
            if name == 'Hips':
                raise ValueError('This LOD has no Hips carrier for the body repair')
            parents = {'Spine1':'Spine','Spine':'LowerBack','LowerBack':'Hips'}
            if name not in parents:
                # Native lower-LOD rigs can drop leg assist bones. Use their
                # surviving leg parent, or Hips for an absent optional helper.
                side='Left'if name.startswith('Left')else'Right'
                fallback=side+'UpLeg'
                if name.startswith('AP_'):
                    parent=next((j['parent'] for j in builder.mod.get('jiggle',[])if j.get('bone')==name),None)
                    if parent is None:
                        raise ValueError('A body repair jiggle carrier is missing from this LOD')
                    name=parent
                    continue
                name=fallback if fallback in by_name else'Hips'
            else:
                name=parents[name]
        h = path_hashes[name]
        if h not in slots:
            slots[h] = len(slots)
            tree['m_BoneNameHashes'].append(h)
            tree['m_BindPose'].append(mat_to(np.linalg.inv(worlds[by_name[name]['boneHash']])))
            tree['m_BonesAABB'].append({'m_Min':as_vec((0,0,0)), 'm_Max':as_vec((0,0,0))})
        mapped.append(slots[h])
    weights = expanded.weights(buf)
    indices = expanded.view(buf,INDEX)
    weights[old_n:] = 0
    indices[old_n:] = 0
    columns = {}
    for k,slot in enumerate(mapped):
        columns.setdefault(slot,np.zeros(added))
        columns[slot] += data['weights'][:,k]
    all_weights=np.stack(list(columns.values()),axis=1)
    all_slots=np.array(list(columns),dtype=np.int64)
    rank=np.argsort(-all_weights,axis=1)[:,:weights.shape[1]]
    selected=np.take_along_axis(all_weights,rank,axis=1)
    selected/=np.maximum(selected.sum(axis=1,keepdims=True),1e-12)
    weights[old_n:,:selected.shape[1]]=selected.astype(weights.dtype)
    expanded.set_weights(buf, weights[old_n:], slice(old_n, None))
    indices[old_n:,:selected.shape[1]]=all_slots[rank].astype(indices.dtype)

    old_indices = index_buffer(tree).astype(np.int64)
    sub = tree['m_SubMeshes'][0]
    if sub['firstByte'] != 0:
        raise ValueError('Unexpected first index offset in body repair target')
    new_triangles = data['triangles'].astype(np.int64) + old_n - sub['baseVertex']
    all_indices = np.concatenate((old_indices,new_triangles.ravel()))
    if all_indices.max() > 65535:
        tree['m_IndexFormat'] = 1
    dtype = np.uint16 if tree['m_IndexFormat']==0 else np.uint32
    raw = all_indices.astype(dtype).tobytes()
    tree['m_IndexBuffer'] = raw if isinstance(tree['m_IndexBuffer'],(bytes,bytearray)) else list(raw)
    sub['indexCount'] = len(all_indices)
    sub['vertexCount'] = old_n + added - sub['firstVertex']
    vd['m_DataSize'] = bytes(buf)
    tree['m_VertexData'] = vd
    pos = expanded.view(buf,POSITION)[:,:3].astype(float)
    lo,hi = pos.min(0),pos.max(0)
    bounds = {'m_Center':as_vec((lo+hi)/2),'m_Extent':as_vec((hi-lo)/2)}
    tree['m_LocalAABB'] = bounds
    sub['localAABB'] = copy.deepcopy(bounds)
    builder.refresh_bone_bounds(tree,expanded,buf)
    return added,len(new_triangles)


def apply_body_repairs(builder):
    from ap_modding.modbuild import LOD_SUFFIXES, VertexLayout, POSITION
    entries = builder.mod.get('body_repairs',[])
    if not isinstance(entries,list) or len(entries)>1:
        raise ValueError('Invalid body repair list')
    for entry in entries:
        data = load_patch(builder,entry)
        if not builder.mod.get('remove_skirt'):
            continue
        lods = 0
        for suffix in LOD_SUFFIXES:
            path = PART.rsplit('_lod0.asset',1)[0]+'_'+suffix+'.asset'
            try:
                part = builder.part_object(path)
            except (KeyError,StopIteration):
                continue
            md = next((m for m in builder.tree(part)['meshDatas'] if m['meshName']==entry['mesh']),None)
            if md is None or md['mesh']['m_PathID']==0:
                continue
            mesh = builder.loader.resolve(part,md['mesh'])
            # Native upper-thigh vertex on LOD0; lower LODs retain the same material.
            original_tree = mesh.tree()
            original_layout = VertexLayout(original_tree['m_VertexData'])
            original_buf = bytearray(original_tree['m_VertexData']['m_DataSize'])
            original_pos = original_layout.view(original_buf,POSITION)[:,:3]
            skin_sample = np.array([-.08377018,1.0118376,.07949593])
            prototype = int(np.argmin(np.sum((original_pos-skin_sample)**2,axis=1)))
            added,triangles = append_mesh(builder,mesh,md['bones'],data,prototype)
            used={int(h)&0xffffffff for h in builder.tree(mesh)['m_BoneNameHashes']}
            for bone in md['bones']:
                h=zlib.crc32(builder.bone_path(md['bones'],bone['boneHash']).encode())
                if h in used and bone['boneHash']not in md['useBoneHashes']:
                    md['useBoneHashes'].append(bone['boneHash'])
            builder.report.meshes.append({'part':path.rsplit('/',1)[-1], 'mesh':entry['mesh'],
                                          'body_vertices_added':added,'body_triangles_added':triangles})
            lods += 1
        if not lods:
            raise ValueError('No installed LOD accepts this body repair')
        builder.report.notes.append(f'Anais 016 waist restored in {lods} mesh detail levels')
