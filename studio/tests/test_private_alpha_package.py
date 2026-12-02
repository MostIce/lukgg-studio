"""Private-alpha packaging (after 0.1.0-alpha.6): the installer finds the official core where the
official installer puts it, and the distributed source carries no machine-specific paths."""
import json
import re
import unittest
from pathlib import Path

STUDIO = Path(__file__).resolve().parents[1]
ROOT = STUDIO.parent


class PrivateAlphaPackage(unittest.TestCase):
    def test_setup_checks_the_official_core_folder(self):
        setup = (STUDIO / "setup.ps1").read_bytes()
        # a BEL character (an escaped "\a") once turned luk-mods\azur-promilia-jp into a wrong folder
        self.assertIsNone(re.search(rb"[\x00-\x08\x0b\x0c\x0e-\x1f]", setup))
        self.assertIn(rb"Join-Path $env:LOCALAPPDATA 'luk-mods\azur-promilia-jp'", setup)
        mod_folder = ROOT / "core/system/mod-folder.js"
        if mod_folder.is_file():
            text = mod_folder.read_text("utf-8")
            self.assertIn("luk-mods", text)
            self.assertIn("'azur-promilia-jp'", text)

    def test_setup_downloads_quietly_and_reports_failures(self):
        setup = (STUDIO / "setup.ps1").read_text("utf-8")
        self.assertIn("$ProgressPreference='SilentlyContinue'", setup)
        self.assertIn("Download failed:", setup)

    def test_no_machine_specific_paths_in_distributed_source(self):
        config = json.loads((STUDIO / "editor-overlay/ap_modding/data/spatial-runtime.json").read_text("utf-8"))
        self.assertNotIn("path", config)  # optional SciPy accelerator: absent means the exact fallback
        pattern = re.compile(r"(?i)\b[A-Z]:\\+(PBZ Modding|Tools\\+LUK\.GG)")
        for folder in ("app", "editor-overlay", "tests"):
            for path in (STUDIO / folder).rglob("*"):
                if path.is_file() and path.suffix in (".py", ".js", ".cs", ".xaml", ".json", ".ps1"):
                    with self.subTest(path=str(path.relative_to(STUDIO))):
                        self.assertIsNone(pattern.search(path.read_text("utf-8", "replace")))


class MissingOfficialCore(unittest.TestCase):
    def test_missing_core_points_to_the_official_installer(self):
        import os
        import sys
        import tempfile
        from unittest.mock import patch
        sys.path.insert(0, str(STUDIO / "app"))
        import service
        with tempfile.TemporaryDirectory(dir=os.environ.get("STUDIO_TEST_ROOT")) as work:
            with patch.dict(os.environ, {"LUKMODS_HOME": str(Path(work) / "no-core")}), \
                 patch.object(service, "ROOT", Path(work) / "studio"):
                with self.assertRaisesRegex(RuntimeError, "official windows-install-azuprojp-mods.bat") as caught:
                    service.core_home()
        self.assertNotIn("private core", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
