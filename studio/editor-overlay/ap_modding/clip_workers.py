"""Parallel proportion pass over character animation clips for one independent edit build.

Each character animation clip lives in its own small bundle. For an independent per-edit build
(selection._build_one_cached) the clips can be read, bone-scaled, serialized and re-encrypted in
separate processes: every worker runs the same functions the sequential pass uses
(proportions._asset, proportions.scale_animation, patchset.bundle_job/_build_bundle) on its own
read-only loader, so each resulting bundle is byte-identical to the sequential result.

Workers never write files. The parent decides which results to use; a clip whose bundle was also
changed by another build step is redone in the parent (see proportions.apply_animations).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

_STATE: dict = {}
MINIMUM = 32  # below this the pool start-up costs more than it saves


def _init(root: str, catalog: str, src: str, workspace: str | None) -> None:
    import warnings

    if src not in sys.path:
        sys.path.insert(0, src)
    if workspace:
        os.environ["AP_STUDIO_WORKSPACE"] = workspace
    warnings.filterwarnings("ignore")
    from ap_modding.assets import AssetLoader
    from ap_modding.installation import GameInstall
    from ap_modding.metadata import decode_global_metadata, recover_bundle_key

    from ap_modding import process_qos

    _STATE["full_speed"] = process_qos.prefer_full_speed()  # the user is waiting on these too
    install = GameInstall(Path(root))
    _STATE["loader"] = AssetLoader(install, Path(catalog))
    _STATE["key"] = recover_bundle_key(decode_global_metadata(install.metadata_path))


def _stats():
    from ap_modding import process_qos
    d = process_qos.diagnostics()
    return os.getpid(), d.get("cpu_s", 0.0), d.get("peak_mb"), _STATE.get("full_speed")


def _clip(job):
    """(path, bindings or None, ref, (file name, path id), bundle bytes or None, worker stats)."""
    path, factors, signatures = job
    from ap_modding.patchset import _build_bundle, bundle_job
    from ap_modding.proportions import _asset, scale_animation

    loader = _STATE["loader"]
    before = set(loader.read_digests)

    def read_packs():
        return tuple(sorted({Path(ref.pack).stem for ref in set(loader.read_digests) - before}))
    try:
        clip = _asset(loader, path, "AnimationClip", required=False)
        if clip is None:
            from ap_modding.proportions import listed
            # "unlisted": no container names it, which only the route's bundles decide (indexable).
            return path, None, None, (None if listed(loader, path) else "unlisted"), None, _stats() + (None, read_packs())
        ref = loader.ref_of(clip.sfile)
        raw = clip.reader.get_raw_data()
        bindings = sorted(p for p, signature in signatures.items() if signature in raw)
        data = None
        if set(bindings) & set(factors):
            tree = clip.tree()
            if scale_animation(tree, factors):
                clip.reader.save_typetree(tree)
                data = _build_bundle(bundle_job(loader, ref, _STATE["key"]))
        # (pid, cpu, peak MB, full speed, SHA-256 of the original it built from, packs it read,
        #  whether the clip was reached through an external PPtr, i.e. the catalog's CAB table)
        stats = _stats() + (loader.read_digests.get(ref), read_packs(), getattr(clip, "external", None))
        return path, bindings, ref, (clip.sfile.name, clip.reader.path_id), data, stats
    finally:
        loader._bundles.clear()  # one clip at a time: worker memory stays small


def summary(results) -> str:
    """Worker-side diagnostics for the activity log (the parent's own figures exclude them)."""
    last = {}
    for result in results:
        if len(result) > 5 and result[5] and result[5][0]:  # pid 0: reused from clip_cache, no worker ran
            pid, cpu, peak, full = result[5][:4]
            previous = last.get(pid)
            if previous is None or cpu >= previous[0]:
                last[pid] = (cpu, peak, full)
    if not last:
        return "Clip workers: no statistics"
    peaks = [peak for _, peak, _ in last.values() if peak]
    full = sum(1 for _, _, f in last.values() if f)
    return (f"Clip workers: {len(last)} processes, CPU {sum(c for c, _, _ in last.values()):.0f}s total, "
            f"peak memory up to {max(peaks) if peaks else '?'} MB each, full-speed request accepted by {full}")


def workers() -> int:
    return max(1, min(8, (os.cpu_count() or 2) - 1))


def run(context: dict, paths: list[str], factors: dict, signatures: dict) -> list:
    """Process clip paths on a bounded pool; results in input order."""
    import multiprocessing
    from concurrent.futures import ProcessPoolExecutor

    windowless = Path(sys.executable).with_name("pythonw.exe")
    if windowless.exists() and sys.prefix == sys.base_prefix:  # same rule as patchset.rebuild_bundles
        multiprocessing.set_executable(str(windowless))
    jobs = [(path, factors, signatures) for path in paths]
    count = min(workers(), len(jobs))
    with ProcessPoolExecutor(count, initializer=_init,
                             initargs=(context["root"], context["catalog"], context["src"],
                                       os.environ.get("AP_STUDIO_WORKSPACE"))) as pool:
        return list(pool.map(_clip, jobs, chunksize=max(1, len(jobs) // (count * 8))))
