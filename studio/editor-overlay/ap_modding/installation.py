"""Installed-client discovery and read-only path validation."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_GAME_ROOT = Path(r"C:\Games\YostarGames\AZUPRO_JP")
PACKAGES = {
    "default": "default_package",
    "static": "static_package",
    "raw-base": "raw_base_package",
    "raw-streaming": "raw_streaming_package",
    "raw-nostreaming": "raw_nostreaming_package",
}


@dataclass(frozen=True)
class GameInstall:
    """Resolved paths for one Azur Promilia PC installation."""

    root: Path

    @classmethod
    def discover(cls, explicit_root: str | Path | None = None) -> GameInstall:
        candidate = explicit_root or os.environ.get("AP_GAME_ROOT") or DEFAULT_GAME_ROOT
        install = cls(Path(candidate).expanduser().resolve())
        install.validate()
        return install

    @property
    def data_dir(self) -> Path:
        return self.root / "AzurPromiliaJP_Data"

    @property
    def metadata_path(self) -> Path:
        return self.data_dir / "il2cpp_data" / "Metadata" / "global-metadata.dat"

    @property
    def resources_dir(self) -> Path:
        return self.data_dir / ".res"

    def package_dir(self, package: str) -> Path:
        if package not in PACKAGES:
            raise ValueError(f"unsupported package: {package}")
        return self.resources_dir / PACKAGES[package]

    def bundle_dir(self, package: str) -> Path:
        return self.package_dir(package) / "BundleFiles"

    def manifest_dir(self, package: str) -> Path:
        return self.package_dir(package) / "ManifestFiles"

    def manifests(self, package: str) -> list[Path]:
        directory = self.manifest_dir(package)
        return sorted(directory.glob("0release_*.bytes"))

    def bundles(self, package: str) -> list[Path]:
        directory = self.bundle_dir(package)
        return sorted(directory.glob("*.r")) if directory.is_dir() else []

    def validate(self) -> None:
        required = (
            self.root / "AzurPromiliaJP.exe",
            self.root / "GameAssembly.dll",
            self.root / "UnityPlayer.dll",
            self.metadata_path,
            self.bundle_dir("default"),
            self.bundle_dir("raw-base"),
            self.bundle_dir("raw-streaming"),
            self.bundle_dir("raw-nostreaming"),
        )
        missing = [path for path in required if not path.exists()]
        if missing:
            formatted = "\n".join(f"- {path}" for path in missing)
            raise FileNotFoundError(f"Azur Promilia installation is incomplete:\n{formatted}")

    def summary(self) -> dict[str, object]:
        return {
            "root": str(self.root),
            "metadata": str(self.metadata_path),
            "packages": {
                package: {
                    "manifests": [str(path) for path in self.manifests(package)],
                    "bundle_files": len(self.bundles(package)),
                }
                for package in PACKAGES
            },
        }
