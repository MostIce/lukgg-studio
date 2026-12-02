"""Display materials for reference renders only; never modifies game/editor assets."""
import io
import numpy as np
from PIL import Image
from ap_modding.export_gltf import CharacterExporter,BASE_COLOR_SLOTS


def hair_color_map(rgba,low,high,part):
    """The hair diffuse stores a red-channel tint ramp, rather than final RGB."""
    a=np.asarray(rgba,dtype=np.float32)/255.0
    rgb=np.asarray(low)[None,None,:]+a[:,:,:1]*(np.asarray(high)-np.asarray(low))[None,None,:]
    rgb=rgb*(1-a[:,:,1:2])+np.asarray(part)[None,None,:]*a[:,:,1:2]
    out=np.asarray(rgba).copy();out[:,:,:3]=np.rint(np.clip(rgb,0,1)*255).astype(np.uint8)
    return out


class PreviewExporter(CharacterExporter):
    def material(self,owner,pptr):
        mat=self.loader.resolve(owner,pptr)
        if mat is None:return super().material(owner,pptr)
        tree=mat.tree();props=tree['m_SavedProperties'];colors=dict(props.get('m_Colors',[]));envs=dict(props.get('m_TexEnvs',[]))
        index=super().material(owner,pptr);entry=self.gltf.materials[index]
        # Do not display the packed hair mask as vivid blue/purple hair.
        if {'_ColorMinR','_ColorMaxR','_PartColor'}<=colors.keys()and '_DiffuseMap'in envs:
            tex=self.loader.resolve(mat,envs['_DiffuseMap']['m_Texture'])
            if tex:
                image=tex.read().image.convert('RGBA')
                color=lambda key:[float(colors[key][c])for c in'rgb']
                pixels=hair_color_map(np.asarray(image),color('_ColorMinR'),color('_ColorMaxR'),color('_PartColor'))
                data=io.BytesIO();Image.fromarray(pixels).save(data,format='PNG')
                self.gltf.images.append({'name':tree['m_Name']+'_display','mimeType':'image/png','bufferView':self.gltf.view(data.getvalue())})
                self.gltf.textures.append({'source':len(self.gltf.images)-1,'sampler':0})
                entry['pbrMetallicRoughness']['baseColorTexture']={'index':len(self.gltf.textures)-1}
        entry['pbrMetallicRoughness']['roughnessFactor']=.8
        entry['doubleSided']=True
        name=tree['m_Name'].lower()
        if any(word in name for word in('hair','eyebrow','eyelash','trans')):
            entry['alphaMode']='MASK';entry['alphaCutoff']=.05
        return index
