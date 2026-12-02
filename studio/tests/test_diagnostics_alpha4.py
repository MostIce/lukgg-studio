"""alpha.4 bug reports: redaction, bounded snapshots, safe archives, nothing else changed."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
import zipfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, os.environ["LUKGG_EDITOR_SOURCE"])
import diagnostics

HOME = r"C:\Users\Tester"
ENV = {"USERPROFILE": HOME, "LOCALAPPDATA": HOME + r"\AppData\Local", "APPDATA": HOME + r"\AppData\Roaming",
       "USERNAME": "Tester", "COMPUTERNAME": "DESKTOP-TEST"}
CTX = {"studio": {"version": "0.1.0-alpha.4", "build": "1.9.0.0", "source": "desktop-1.9"},
       "game": {"client": "default_package 3299062"}, "core": {"version": "0.5.0", "integration": "ok"},
       "selection": {"asset": ["Luruka_as_Lan_Xiangzi_005_to_053"], "assetOff": [], "charactersOff": [],
                     "donorUse": {"Luruka_as_Lan_Xiangzi_005_to_053": "edited"}, "language": "en", "noFade": True,
                     "gameDir": r"C:\Users\Tester\Games\AZUPRO_JP"},
       "recovery": {"journal": False, "coreOriginals": "verified", "guard": "none"}}


class Diagnostics(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=os.environ["STUDIO_TEST_ROOT"])
        self.addCleanup(temp.cleanup)
        self.data = Path(temp.name) / "data"
        self.data.mkdir()
        for p in (patch.dict(os.environ, ENV), patch.object(diagnostics.getpass, "getuser", return_value="Tester"),
                  patch.object(diagnostics.socket, "gethostname", return_value="DESKTOP-TEST")):
            p.start()
            self.addCleanup(p.stop)

    def test_redaction(self):
        text = (r"Path C:\Users\Tester\AppData\Local\luk-mods\x and c:/users/tester/Desktop/a.png by Tester on DESKTOP-TEST "
                "mail me@example.com token=abcdef123456 Authorization: Bearer zzzzzzzzzz ghp_" + "a" * 36)
        out = diagnostics.redact(text)
        for secret in ("Tester", "tester", "DESKTOP-TEST", "me@example.com", "abcdef123456", "zzzzzzzzzz", "ghp_aaaa"):
            self.assertNotIn(secret, out)
        self.assertIn(r"%LOCALAPPDATA%\luk-mods", out)
        self.assertIn("%USERPROFILE%/Desktop", out)
        sha = "f51d93fdc1a6bd5d45ff716cf7d860bd161c55636f6f5dd763b6318aa94ce018"
        self.assertIn(sha, diagnostics.redact("originalSha " + sha))  # hashes stay: they are evidence

    def test_failure_snapshot_is_frozen_bounded_and_retained(self):
        try:
            raise RuntimeError("Outfit asset types do not match: 108002/timeline_UIDToE.playable (" + HOME + ")")
        except RuntimeError as error:
            path = diagnostics.record_failure(self.data, "prepare", error, {"selection": CTX["selection"], "extra": "x" * 400000})
        snap = json.loads(path.read_text("utf-8"))
        self.assertEqual(snap["operationLabel"], "Prepare")
        self.assertIn("timeline_UIDToE", snap["error"])
        self.assertNotIn("Tester", path.read_text("utf-8"))
        self.assertLessEqual(path.stat().st_size, diagnostics.FAILURE_MAX)
        self.assertEqual(snap["selection"]["asset"], ["Luruka_as_Lan_Xiangzi_005_to_053"])
        self.assertNotIn("gameDir", snap["selection"])
        for i in range(diagnostics.KEEP_FAILURES + 5):
            diagnostics.record_failure(self.data, "start", ValueError(str(i)), {})
        self.assertEqual(len(list((self.data / "diagnostics/failures").glob("*.json"))), diagnostics.KEEP_FAILURES)

    def test_export_contents_and_safety(self):
        (self.data / "activity.log").write_text(("line by Tester in " + HOME + "\n") * 40000, "utf-8")  # oversized
        shot = self.data / "shot.png"
        from PIL import Image
        Image.new("RGB", (8, 8), (10, 20, 30)).save(shot, "PNG")
        with open(shot, "ab") as f:
            f.write(b"APPENDED-SECRET Tester")  # trailing data after the image must not survive
        fake = self.data / "fake.png"
        fake.write_bytes(b"MZ not an image")
        other = self.data / "notes.txt"
        other.write_text("private", "utf-8")
        before = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in self.data.rglob("*") if p.is_file()}
        diagnostics.record_failure(self.data, "start", RuntimeError("The saved original of 0release_default_package_3299062.bytes is missing or damaged."), {})
        result = diagnostics.export(self.data, {"category": "Game files or recovery", "happened": "Error from " + HOME,
                                                "screenshots": [str(shot), str(fake), str(other)]}, CTX,
                                    {"activity.log": self.data / "activity.log", "missing.log": self.data / "nope.log"})
        with zipfile.ZipFile(result["path"]) as z:
            names = z.namelist()
            self.assertIn("REPORT.md", names)
            self.assertIn("report.json", names)
            self.assertIn("screenshots/screenshot-1.png", names)
            self.assertNotIn(b"APPENDED-SECRET", z.read("screenshots/screenshot-1.png"))
            self.assertFalse(any(n.endswith(("fake.png", "notes.txt")) or "missing" in n for n in names))
            self.assertTrue(all(not n.startswith(("/", "\\")) and ".." not in n.split("/") for n in names))
            log = z.read("logs/activity.log").decode("utf-8")
            self.assertLessEqual(len(log.encode("utf-8")), diagnostics.LOG_TAIL)
            body = "".join(z.read(n).decode("utf-8", "replace") for n in names if not n.startswith("screenshots/"))
            self.assertNotIn("Tester", body)
            report = json.loads(z.read("report.json"))
            self.assertEqual(report["schema"], 1)
            self.assertNotIn("gameDir", report["selection"])
        self.assertEqual(len(result["notes"]), 2)
        self.assertIn("missing or damaged", result["markdown"])
        after = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in before}
        self.assertEqual(before, after)  # nothing outside data/diagnostics changed

    def test_concurrent_exports_and_retention(self):
        results = []
        threads = [threading.Thread(target=lambda: results.append(diagnostics.export(self.data, {}, CTX, {}))) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len({r["path"] for r in results}), 4)
        for _ in range(diagnostics.KEEP_EXPORTS + 2):
            diagnostics.export(self.data, {}, CTX, {})
        self.assertLessEqual(len(list((self.data / "diagnostics/exports").glob("*.zip"))), diagnostics.KEEP_EXPORTS)
        self.assertEqual(list((self.data / "diagnostics/exports").glob("*.writing")), [])

    def test_codex_redaction_probes(self):
        cases = ['{"token": "abc123secret", "refresh_token":"zz9988"}', "url?access_token=QWERTY12345&x=1",
                 "Authorization: Bearer " + "A" * 700 + "TAILSECRET", "mail Tester@example.com", "password = hunter22"]
        out = diagnostics.redact("\n".join(cases))
        for secret in ("abc123secret", "zz9988", "QWERTY12345", "TAILSECRET", "example.com", "hunter22", "Tester"):
            self.assertNotIn(secret, out)
        self.assertNotIn("Tester", diagnostics.redact_text("Prepare failed for Tester"))

    def test_snapshot_is_valid_json_within_the_byte_cap(self):
        context = {"selection": {"asset": ["é" * 5000] * 200}, "request": {"name": "ü" * 600000}}
        path = diagnostics.record_failure(self.data, "prepare", RuntimeError("x" * 900000), context)
        self.assertLessEqual(path.stat().st_size, diagnostics.FAILURE_MAX)
        json.loads(path.read_text("utf-8"))

    def test_unknown_category_and_long_text_are_bounded(self):
        fields = diagnostics.report_fields({"category": "rm -rf", "steps": "x" * 10000})
        self.assertEqual(fields["category"], "Other")
        self.assertLessEqual(len(fields["steps"]), 4000)


if __name__ == "__main__":
    unittest.main()
