import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/_shared"))
import artifact_reuse as reuse

UID = "01900000-0000-7000-8000-000000000001"
ID = "vfa1_" + UID
DATA = b"test original"
HIT = dict(status="hit", mime="image/png", artifact_id=ID, sha256=hashlib.sha256(DATA).hexdigest(), size=len(DATA))
TARGET = f"/v2/artifacts/uploads/{UID}/content"


class ReuseTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "still.png"
        self.put = Mock()
        self.call = Mock()

    def run_import(self, *results):
        self.call.side_effect = results
        return reuse.resolve(self.call, UID, path=self.path, write_id=UID, mime="image/png", put=self.put)

    def test_reference_handoff_and_text(self):
        self.assertIsNone(reuse.resolve(self.call, UID))
        self.call.assert_not_called()
        self.call.return_value = HIT
        result = reuse.resolve(self.call, UID, artifact_id=ID)
        self.assertEqual(result["artifact_id"], ID)
        self.call.assert_called_once_with("artifact.lookup", {"project_id": UID, "artifact_id": ID})

    def test_partial_delivery_and_repair(self):
        with self.assertRaises(reuse.ReuseError):
            reuse.download_pair(self.path, HIT, lambda f: f.write(b"broken"))
        self.assertFalse(self.path.exists())
        self.path.write_bytes(DATA)
        fetch = Mock()
        path, meta = reuse.download_pair(self.path, dict(HIT, url="private"), fetch)
        fetch.assert_not_called()
        self.assertEqual(meta.name, "still.png.json")
        self.assertEqual(json.loads(meta.read_bytes()), reuse.receipt(HIT))
        self.assertEqual(path.read_bytes(), DATA)
        self.run_import(HIT)
        self.assertEqual(self.call.call_args.args[1]["artifact_id"], ID)
        self.put.assert_not_called()

    def test_lookup_failure_never_imports(self):
        reuse.download_pair(self.path, HIT, lambda f: f.write(DATA))
        for response in ({"status": "miss"}, {"status": "ambiguous"}, None,
                         dict(HIT, size=1), dict(HIT, artifact_id=ID[:-1]+"2"), TimeoutError()):
            with self.assertRaises((reuse.ReuseError, TimeoutError)):
                self.run_import(response)
        self.put.assert_not_called()

    def test_local_hit_and_denial_without_sidecar(self):
        self.path.write_bytes(DATA)
        for failure in (PermissionError(), TimeoutError(), {"status": "ambiguous"}):
            with self.assertRaises((PermissionError, TimeoutError, reuse.ReuseError)):
                self.run_import(failure)
        self.run_import(HIT)
        self.assertEqual(self.call.call_count, 4)
        self.assertEqual(reuse.read_sidecar(self.path), reuse.receipt(HIT))
        self.put.assert_not_called()

    def test_prepare_race_and_recovery(self):
        self.path.write_bytes(DATA)
        miss = {"status": "miss"}
        with self.assertRaises(reuse.ReuseError):
            self.run_import(miss, {"status": "pending"})
        with self.assertRaises(reuse.ReuseError):
            self.run_import(miss, dict(status="prepared", upload_id=UID, content_path="https://invalid"))
        self.put.assert_not_called()
        with self.assertRaises(TimeoutError):
            self.run_import(miss, dict(status="prepared", upload_id=UID, content_path=TARGET), TimeoutError())
        self.assertEqual(self.run_import(miss, dict(status="ready", upload_id=UID), HIT)["artifact_id"], ID)
        self.assertEqual(self.put.call_count, 1)
        self.assertEqual(self.put.call_args.args[0], TARGET)

    def test_edited_bytes_use_new_lookup(self):
        reuse.download_pair(self.path, HIT, lambda f: f.write(DATA))
        self.path.write_bytes(b"edit")
        new = dict(HIT, size=4, sha256=hashlib.sha256(b"edit").hexdigest(), artifact_id=ID[:-1]+"2")
        with self.assertRaises(reuse.ReuseError):
            self.run_import(new)
        self.call.assert_not_called()
        self.call.side_effect = [{"status": "miss"}, new]
        reuse.resolve(self.call, UID, path=self.path, write_id=UID, mime="image/png",
                      put=self.put, confirmed_sha256=new["sha256"])
        self.assertEqual(self.call.call_args_list[0].args[1]["sha256"], new["sha256"])
        self.assertEqual(reuse.read_sidecar(self.path), reuse.receipt(new))
        self.put.assert_not_called()

    def test_conflict_never_overwrites(self):
        reuse.download_pair(self.path, HIT, lambda f: f.write(DATA))
        with self.assertRaises(reuse.ReuseError):
            reuse.resolve(self.call, UID, path=self.path, artifact_id=ID[:-1]+"2")
        self.call.assert_not_called()
        self.assertEqual(reuse.read_sidecar(self.path)["artifact_id"], ID)

    def test_standalone_media_guides_match_shared_source(self):
        shared = (ROOT / "skills/_shared/artifact-reuse.md").read_bytes()
        for kind in ("image", "video"):
            with self.subTest(kind=kind):
                refs = ROOT / f"skills/verdantflare-atomic-{kind}/references"
                self.assertEqual((refs / "common-artifact-reuse.md").read_bytes(), shared)

    def test_public_packages(self):
        sys.path.insert(0, str(ROOT / "src/hub-skill-release"))
        import public_projection as projection
        recipe = json.loads((ROOT / "src/hub-skill-release/recipes/public.json").read_bytes())
        for item in recipe["skills"]:
            sid = item["id"]
            files = item["files"]
            name = "references/common-artifact-reuse.md"
            self.assertIn(name, files)
            self.assertEqual((ROOT / projection.source_path(sid, name)).read_bytes(),
                             (ROOT / "skills/_shared/artifact-reuse.md").read_bytes())
            for doc in ("references/common-crew-transfer.md", "references/common-project-world.md"):
                raw = (ROOT / projection.source_path(sid, doc)).read_bytes()
                self.assertIn(b"(common-artifact-reuse.md)", projection.document(sid, doc, raw))
            if sid == "verdantflare-atomic-artifact" or any(p.endswith(("/video_client.py", "/image_client.py", "/prepare_voice_profile.py")) for p in files):
                self.assertIn("scripts/artifact_reuse.py", files)

    def test_desktop_sources(self):
        sys.path.insert(0, str(ROOT / "src/desktop-skill-delivery"))
        import delivery
        self.assertIn("scripts/artifact_reuse.py", delivery.ALLOW[delivery.A])
        for pkg, files in delivery.ALLOW.items():
            if "references/common-project-world.md" not in files:
                continue
            for name in ("references/common-artifact-reuse.md", "references/common-project-world.md"):
                self.assertIn(name, files)
                source = ROOT / delivery.source_key(pkg, name)
                raw = delivery.transform(pkg, name, source.read_bytes())
                if name.endswith("project-world.md"):
                    self.assertIn(b"(common-artifact-reuse.md)", raw)
                else:
                    self.assertEqual(raw, (ROOT / "skills/_shared/artifact-reuse.md").read_bytes())
            if pkg in (delivery.VIDEO, delivery.SPEECH, "verdantflare-image"):
                name = "scripts/artifact_reuse.py"
                self.assertIn(name, files)
                raw = (ROOT / delivery.source_key(pkg, name)).read_bytes()
                self.assertEqual(delivery.transform(pkg, name, raw), raw)
