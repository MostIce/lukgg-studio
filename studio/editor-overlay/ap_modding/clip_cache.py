"""Reuse of proportion-adjusted animation clip bundles across builds (1.2).

In an independent single-character build (selection._build_one_cached) each clip that carries a
scaled bone channel is read, scaled and re-encrypted as one whole bundle by clip_workers._clip.
That bundle is a pure function of:

* the clip bundle's exact original bytes (SHA-256 of BundleRef.read, which honours the recovery
  journal, i.e. the same bytes the worker reads);
* the clip path and the bundle it resolves from (the animation index proves the lookup route and
  the resolved bundle are byte-identical: animation_index.AnimationIndex.lookup);
* every per-path scale factor (proportions.apply_animations' path_factors, which already fold in
  height, rig proportions, the skeleton's path-to-bone map and the bind-pose scale rules);
* the bundle encryption key (the game's global metadata) and the builder code
  (selection._builder_code_digest, which covers scale_animation, patchset and clip_workers).

An entry stores the worker's complete result for one clip. A hit is fed through the same
proportions.merge_clip_results as a fresh worker result, so a bundle that another change touches,
or that holds more than one scaled clip, is still redone in-process: a cached bundle is never used
where other assets in it need rebuilding. Multi-character (sequential) builds never use the cache.

Entries are published atomically (payload first, then the JSON record naming its SHA-256) and are
re-verified on every read. Anything missing, unreadable, mismatched or ambiguous is a miss and
falls back to the normal worker path. Only the most recently used factor sets per character are
kept (the cache is disposable: deleting it costs one rebuild of the clip pass).
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
from pathlib import Path

FORMAT = 1
KEEP_FACTOR_SETS = 3
BUDGET = 3 * 1024 ** 3  # bytes across all characters; least recently used factor sets go first


def _record_check(record) -> str:
    return _digest("record", json.dumps({k: v for k, v in record.items() if k != "check"}, sort_keys=True))


def _digest(*parts) -> str:  # noqa: E302
    h = hashlib.sha256()
    for part in parts:
        h.update(part if isinstance(part, bytes) else str(part).encode("utf-8"))
        h.update(b"\0")
    return h.hexdigest()


def factor_key(path_factors: dict) -> str:
    """Exact identity of the scale factors (repr keeps every float bit). A per-axis factor
    (Head width/depth) is a tuple; uniform factors keep the identity they always had."""
    def exact(f):
        return repr(tuple(float(v) for v in f)) if isinstance(f, (tuple, list)) else repr(float(f))
    return _digest("factors", json.dumps(sorted((int(p), exact(f)) for p, f in path_factors.items())))


class ClipCache:
    def __init__(self, loader, cid, path_factors, root=None, builder_identity=None):
        from ap_modding import selection

        self.loader, self.cid = loader, str(cid)
        self.root = Path(root) if root else selection.WORKSPACE / "cache" / "animation-clips"
        code = Path(__file__).parent
        builder = builder_identity if builder_identity is not None else selection._builder_code_digest(code).hex()
        with open(loader.install.metadata_path, "rb") as fh:
            metadata = hashlib.file_digest(fh, "sha256").hexdigest()
        self.factors = factor_key(path_factors)
        self.identity = _digest("clip-cache", FORMAT, builder, metadata, self.cid, self.factors)
        self.folder = self.root / self.cid / self.identity[:24]
        self.hits = self.misses = self.stored = 0
        self.used = set()

    def _key(self, path, ref, original_sha) -> str:
        return _digest(self.identity, path, ref.src, ref.pack, ref.offset, ref.size, original_sha)

    def lookup(self, path, ref):
        """A complete worker-style result for `path`, or None (always safe to treat as a miss).
        Thread-safe: only reads files and updates counters."""
        try:
            original = ref.read(self.loader.install)
        except OSError:
            self.misses += 1
            return None
        original_sha = hashlib.sha256(original).hexdigest()
        key = self._key(path, ref, original_sha)
        try:
            record = json.loads((self.folder / f"{key}.json").read_text("utf-8"))
            valid = (isinstance(record, dict) and record.get("check") == _record_check(record)
                     and record.get("format") == FORMAT and record.get("kind") in ("bundle", "unchanged")
                     and record.get("path") == path and record.get("ref") == [ref.src, ref.pack, ref.offset, ref.size]
                     and record.get("original") == original_sha
                     and isinstance(record.get("asset"), list) and len(record["asset"]) == 2
                     and isinstance(record["asset"][0], str) and isinstance(record["asset"][1], int)
                     and isinstance(record.get("bindings"), list) and all(isinstance(b, int) for b in record["bindings"])
                     and isinstance(record.get("packs"), list) and all(isinstance(p, str) for p in record["packs"])
                     and isinstance(record.get("external"), bool))
            if not valid:
                raise ValueError("invalid record")
            if record["kind"] == "bundle":
                data = (self.folder / f"{key}.bin").read_bytes()
                if record.get("data") != hashlib.sha256(data).hexdigest():
                    raise ValueError("payload mismatch")
            elif record.get("data") is not None:
                raise ValueError("unexpected payload")
            else:
                data = None
        except (OSError, ValueError, AttributeError, TypeError):
            self.misses += 1
            return None
        self.hits += 1
        self.used.add(key)
        # Same shape as clip_workers._clip; statistics carry the original digest and packs read.
        return (path, record["bindings"], ref, tuple(record["asset"]), data,
                (0, 0.0, None, None, original_sha, tuple(record["packs"]), record["external"]))

    def store(self, result) -> None:
        """Publish one fresh worker result the build used (a prebuilt bundle, or "no change")."""
        path, bindings, ref, asset_id, data, stats = result[:6]
        if ref is None or bindings is None or not isinstance(asset_id, tuple) or not stats or len(stats) < 7 \
                or not stats[4] or not isinstance(stats[6], bool):
            return
        key = self._key(path, ref, stats[4])
        record = {"format": FORMAT, "kind": "unchanged" if data is None else "bundle", "path": path,
                  "ref": [ref.src, ref.pack, ref.offset, ref.size], "original": stats[4],
                  "data": None if data is None else hashlib.sha256(data).hexdigest(), "asset": [str(asset_id[0]), int(asset_id[1])],
                  "bindings": sorted(int(b) for b in bindings), "packs": sorted(str(p) for p in stats[5]),
                  "external": stats[6]}
        record["check"] = _record_check(record)
        import threading
        import uuid
        tag = f".{os.getpid()}-{threading.get_ident()}-{uuid.uuid4().hex[:8]}.tmp"
        temps = []
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            if data is not None:  # "no change needed" records have no payload
                temps.append(self.folder / f"{key}.bin{tag}")
                temps[-1].write_bytes(data)
                os.replace(temps[-1], self.folder / f"{key}.bin")
            temps.append(self.folder / f"{key}.json{tag}")
            temps[-1].write_text(json.dumps(record), "utf-8")
            os.replace(temps[-1], self.folder / f"{key}.json")  # the record commits the entry
            self.stored += 1
            self.used.add(key)
        except OSError:
            pass  # a cache that cannot be written only costs speed
        finally:
            for temp in temps:
                try:
                    temp.unlink(missing_ok=True)
                except OSError:
                    pass

    def finish(self, complete=True) -> None:
        """After a successful clip pass: drop entries of this factor set that the pass no longer
        needed (superseded game files, interrupted writes), mark the set used, keep only the most
        recently used KEEP_FACTOR_SETS per character and stay within BUDGET bytes overall."""
        try:
            if not self.folder.is_dir():
                return
            if complete:
                for item in self.folder.iterdir():
                    stem = item.name.split(".", 1)[0]
                    if item.name != "used" and stem not in self.used:
                        item.unlink(missing_ok=True)
            (self.folder / "used").write_text(str(time.time()), "utf-8")
            def used(p):
                try:
                    return (p / "used").stat().st_mtime
                except OSError:
                    return 0.0
            for old in sorted((p for p in (self.root / self.cid).iterdir() if p.is_dir()), key=used, reverse=True)[KEEP_FACTOR_SETS:]:
                if old.resolve().is_relative_to(self.root.resolve()):
                    shutil.rmtree(old, ignore_errors=True)
            sets = sorted((p for c in self.root.iterdir() if c.is_dir() for p in c.iterdir() if p.is_dir()), key=used, reverse=True)
            total = 0
            for folder in sets:
                total += sum(f.stat().st_size for f in folder.iterdir() if f.is_file())
                if total > BUDGET and folder != self.folder and folder.resolve().is_relative_to(self.root.resolve()):
                    shutil.rmtree(folder, ignore_errors=True)
        except OSError:
            pass

    def summary(self) -> str:
        return f"Adjusted-clip cache: {self.hits} reused, {self.misses} not cached, {self.stored} stored"
