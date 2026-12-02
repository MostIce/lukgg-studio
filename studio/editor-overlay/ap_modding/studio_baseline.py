"""Read-only game identity shared with Blender; no asset/decryption dependencies."""
import os
from ap_modding.installer import original_path
from ap_modding.studio_source import digest


def baseline(install):
    manifests=install.manifests('default')
    if not manifests:raise FileNotFoundError('no default_package manifest in the client cache')
    manifest=manifests[-1]
    return {'root':os.path.normcase(str(install.root.resolve())),'manifest':manifest.name,
            'manifest_sha256':digest(original_path(install,manifest)),
            'metadata_sha256':digest(install.metadata_path)}
