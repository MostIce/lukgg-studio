"""Fast exact neighbour lookup, with the original tie handling retained."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

_tree_type = None
_checked = False


def tree_type():
    global _tree_type, _checked
    if not _checked:
        _checked = True
        try:
            from scipy.spatial import cKDTree
        except ImportError:
            try:
                config = json.loads((Path(__file__).with_name('data')/'spatial-runtime.json').read_text('utf-8'))
                runtime = Path(config['path'])
                if not (runtime/'scipy').is_dir():
                    return None
                sys.path.insert(0,str(runtime))
                from scipy.spatial import cKDTree
            except (ImportError,OSError,ValueError,KeyError):
                return None
        _tree_type = cKDTree
    return _tree_type


SCRATCH_BUDGET = 1 << 30  # bytes of simultaneous per-chunk scratch allowed across threads


def _legacy_workers(sources: int = 0, budget: int | None = None):
    """Threads for the brute-force pass, bounded by cores and by scratch memory: one 512-row
    chunk holds a 512 x sources x 3 float32 difference array (12 B per pair), its float32
    distances (4 B) and argpartition's int64 indices (8 B)."""
    import os
    budget = SCRATCH_BUDGET if budget is None else budget
    by_memory = budget // max(1, 512 * max(1, sources) * 24)
    return max(1, min(8, (os.cpu_count() or 2) // 2, by_memory))


def legacy_transfer(src_pos, src_val, dst_pos, k=4):
    """Brute-force reference transfer. Each 512-row chunk is independent and NumPy releases the
    GIL for these array operations, so chunks run on a bounded thread pool. The arithmetic per
    row is unchanged, so the result is bit-identical to the sequential loop."""
    out = np.zeros((len(dst_pos),src_val.shape[1]))
    src = src_pos.astype(np.float32)
    kk=min(k,len(src))

    def chunk(start):
        part=dst_pos[start:start+512].astype(np.float32)
        d2=((part[:,None,:]-src[None,:,:])**2).sum(-1)
        near=np.argpartition(d2,kk-1,axis=1)[:,:kk]
        dist=np.take_along_axis(d2,near,axis=1)
        weights=1.0/(dist+1e-10)
        weights/=weights.sum(axis=1,keepdims=True)
        out[start:start+512]=np.einsum('nk,nkc->nc',weights,src_val[near])

    starts=range(0,len(dst_pos),512)
    threads=min(_legacy_workers(len(src)),len(starts))
    if threads<2:
        for start in starts:
            chunk(start)
        return out
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(threads) as pool:
        for _ in pool.map(chunk,starts):  # propagate any worker exception
            pass
    return out


def transfer(src_pos, src_val, dst_pos, k=4):
    kind=tree_type()
    if kind is None or len(src_pos)<16 or len(dst_pos)<16:
        return legacy_transfer(src_pos,src_val,dst_pos,k)
    src=src_pos.astype(np.float32)
    dst=dst_pos.astype(np.float32)
    kk=min(k,len(src))
    query_k=min(kk+1,len(src))
    tree=kind(src)
    distances,near=tree.query(dst,k=list(range(1,query_k+1)),eps=0.0,workers=1)
    chosen=near[:,:kk]
    d2=((dst[:,None,:]-src[chosen])**2).sum(-1)
    weights=1.0/(d2+1e-10)
    weights/=weights.sum(axis=1,keepdims=True)
    result=np.einsum('nk,nkc->nc',weights,src_val[chosen])
    if query_k>kk:
        # Float32 distance rounding and equal-distance UV seam vertices must
        # retain NumPy argpartition's previous choice of the boundary neighbour.
        ambiguous=np.isclose(distances[:,kk-1],distances[:,kk],rtol=4e-6,atol=1e-12)
        if ambiguous.any():
            unique,inverse=np.unique(dst[ambiguous],axis=0,return_inverse=True)
            old=legacy_transfer(src,src_val,unique,k)
            result[ambiguous]=old[inverse]
    return result
