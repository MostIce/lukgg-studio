"""Asset catalog: maps asset paths and CAB names to bundles inside pack files.

Built from a bundle index (JSONL, one record per bundle) and filtered to the
packs listed in the client's current manifest, so stale base-install copies
are never used.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import tempfile
import uuid
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from ap_modding.installation import GameInstall
from ap_modding.installer import original_path
from ap_modding.yoo_manifest import Manifest

SCHEMA = """
CREATE TABLE bundle (id INTEGER PRIMARY KEY, src TEXT, pack TEXT, offset INTEGER, size INTEGER);
CREATE TABLE path (path TEXT, bundle INTEGER);
CREATE TABLE cab (cab TEXT PRIMARY KEY, bundle INTEGER);
CREATE TABLE pack (name TEXT PRIMARY KEY, size INTEGER, crc INTEGER);
CREATE INDEX path_path ON path(path);
"""


@dataclass(frozen=True)
class BundleRef:
    src: str
    pack: str
    offset: int
    size: int

    def file(self, install: GameInstall) -> Path:
        if self.src == "cache":
            return install.bundle_dir("default") / self.pack
        return install.data_dir / "StreamingAssets" / ".res" / "default_package" / self.pack

    def read(self, install: GameInstall) -> bytes:
        """The original bundle bytes (from the backup if a mod replaced this pack)."""
        with original_path(install, self.file(install)).open("rb") as handle:
            handle.seek(self.offset)
            return handle.read(self.size)


def current_manifest(install: GameInstall) -> Path:
    manifests = install.manifests("default")
    if not manifests:
        raise FileNotFoundError("no default_package manifest in the client cache")
    return manifests[-1]


class DamagedCatalog(RuntimeError):
    """SQLite recognized corruption in the dedicated catalog file."""


def catalog_intact(path):
    """A busy/inaccessible database is an error, not permission to replace it."""
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            return db.execute("PRAGMA quick_check(1)").fetchone() == ("ok",)
    except sqlite3.DatabaseError as error:
        if not corruption(error):
            raise
        return False


def corruption(error):
    return getattr(error, "sqlite_errorcode", 0) & 255 in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB)


def build(index_jsonl: Path, install: GameInstall, out: Path, *, log=print, verify_source=lambda: None) -> dict[str, int]:
    from ap_modding.workspace_lock import locked

    with locked(out.with_name(out.name + ".publication.lock")):
        manifest_path = original_path(install, current_manifest(install))
        live = Manifest.load(manifest_path).pack_fingerprints()
        if out.exists() and not catalog_intact(out):
            return recover(index_jsonl, out, live, log, verify_source)
        try:
            return populate(index_jsonl, out, live, verify_source)
        except sqlite3.DatabaseError as error:
            if not corruption(error) or not out.exists() or catalog_intact(out):
                raise
            return recover(index_jsonl, out, live, log, verify_source)


def recover(index_jsonl, out, live, log, verify_source):
    """Verify the replacement before preserving and switching the damaged catalog."""
    from ap_modding.installer import sha256_file

    sidecars = [out.with_name(out.name + suffix) for suffix in ("-journal", "-wal", "-shm")]
    if any(path.exists() for path in sidecars):
        raise DamagedCatalog("Catalog recovery is blocked by SQLite journal files. Close other catalog users and retry; the database was preserved.")
    original_hash = sha256_file(out)
    with tempfile.TemporaryDirectory(prefix=".catalog-recovery-", dir=out.parent) as work:
        replacement = Path(work) / out.name
        result = populate(index_jsonl, replacement, live, verify_source)
        if not catalog_intact(replacement):
            raise DamagedCatalog("The rebuilt catalog failed SQLite verification. The original was preserved.")
        verify_source()
        saved = out.with_name(out.name + ".damaged-" + uuid.uuid4().hex)
        shutil.copy2(out, saved)
        if sha256_file(saved) != original_hash or sha256_file(out) != original_hash or any(path.exists() for path in sidecars):
            raise DamagedCatalog(f"The damaged catalog changed during recovery. Inspect {saved} and retry when the workspace is idle.")
        try:
            replacement.replace(out)
        except PermissionError as error:
            raise DamagedCatalog(f"Windows blocked catalog replacement. Close other catalog users and check workspace access. Diagnostic copy: {saved}") from error
        log(f"Recovered the asset catalog. Damaged copy: {saved}")
        return result


def populate(index_jsonl, out, live, verify_source):
    # SQLite publishes through its rollback journal. Windows readers can keep idle
    # connections open, and a failed build rolls back to the previous catalog.
    out.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(out, timeout=5)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        for table in ("bundle", "path", "cab", "pack"):
            db.execute(f"DROP TABLE IF EXISTS {table}")
        for statement in SCHEMA.strip().split(";"):
            if statement.strip():
                db.execute(statement)
        kept = skipped = 0
        with index_jsonl.open(encoding="utf-8") as handle:
            for line in handle:
                rec = json.loads(line)
                name = Path(rec["pack"]).stem
                if name not in live:
                    skipped += 1
                    continue
                signature = (rec.get("pack_size"), rec.get("pack_crc"))
                if None not in signature and signature != live[name]:
                    skipped += 1
                    continue
                db.execute("INSERT OR IGNORE INTO pack VALUES (?, ?, ?)", (name, *live[name]))
                if "error" in rec:
                    skipped += 1
                    continue
                cur = db.execute(
                    "INSERT INTO bundle (src, pack, offset, size) VALUES (?, ?, ?, ?)",
                    (rec["src"], rec["pack"], rec["offset"], rec["size"]),
                )
                bid = cur.lastrowid
                db.executemany("INSERT INTO path VALUES (?, ?)", [(p, bid) for p in rec["container"]])
                db.executemany(
                    "INSERT OR REPLACE INTO cab VALUES (?, ?)", [(c.lower(), bid) for c in rec["cabs"]]
                )
                kept += 1
        verify_source()
    return {"bundles": kept, "skipped": skipped}


class Catalog:
    def __init__(self, db_path: Path):
        # sqlite would create an empty file for a missing catalog, which then looks built
        db_path = Path(db_path)
        if not db_path.is_file() or db_path.stat().st_size == 0:
            raise FileNotFoundError(
                "The game files have not been read yet: let the launcher's first start finish."
            )
        self.db = sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.db.close()

    def by_path(self, asset_path: str) -> BundleRef:
        refs = self.all_by_path(asset_path)
        if not refs:
            raise KeyError(asset_path)
        return refs[0]

    def all_by_path(self, asset_path: str) -> list[BundleRef]:
        """Every bundle whose serialized data mentions the path (owner and referrers)."""
        rows = self.db.execute(
            "SELECT src, pack, offset, size FROM path JOIN bundle ON bundle.id = path.bundle WHERE path.path = ?",
            (asset_path,),
        ).fetchall()
        return [BundleRef(*row) for row in rows]

    def by_cab(self, cab: str) -> BundleRef:
        row = self.db.execute(
            "SELECT src, pack, offset, size FROM cab JOIN bundle ON bundle.id = cab.bundle WHERE cab.cab = ?",
            (cab.lower(),),
        ).fetchone()
        if row is None:
            raise KeyError(cab)
        return BundleRef(*row)

    def search(self, pattern: str, limit: int = 200) -> list[str]:
        rows = self.db.execute(
            "SELECT path FROM path WHERE path LIKE ? ORDER BY path LIMIT ?", (pattern, limit)
        )
        return [r[0] for r in rows]
