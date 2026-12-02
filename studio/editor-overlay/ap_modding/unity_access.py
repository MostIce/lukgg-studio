"""Configure UnityPy for the client's bundle format and inspect bundles."""

from __future__ import annotations

import hashlib
from collections import Counter
from pathlib import Path

from ap_modding.metadata import decode_global_metadata, recover_bundle_key

UNITY_VERSION = "2022.3.62f3"
UNITY3D_SIGNATURE = b"#$manjuuunity*!@"


def configure_unitypy(metadata_path: str | Path):
    import UnityPy
    import UnityPy.config
    import UnityPy.helpers.ArchiveStorageManager as archive

    metadata = decode_global_metadata(metadata_path)
    key = recover_bundle_key(metadata)
    archive.UNITY3D_SIGNATURE = UNITY3D_SIGNATURE
    UnityPy.set_assetbundle_decrypt_key(key)
    UnityPy.config.FALLBACK_UNITY_VERSION = UNITY_VERSION
    return UnityPy, hashlib.sha256(key).hexdigest()


def summarize_bundle(bundle_path: str | Path, metadata_path: str | Path) -> dict[str, object]:
    source = Path(bundle_path).expanduser().resolve()
    unitypy, key_sha256 = configure_unitypy(metadata_path)
    environment = unitypy.load(str(source))
    object_types = Counter(str(obj.type.name) for obj in environment.objects)
    return {
        "bundle": str(source),
        "size": source.stat().st_size,
        "unity_version": UNITY_VERSION,
        "bundle_key_sha256": key_sha256,
        "objects": sum(object_types.values()),
        "object_types": dict(sorted(object_types.items())),
    }
