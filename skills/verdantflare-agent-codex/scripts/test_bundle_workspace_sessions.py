import json
import shutil
import tempfile
import unittest
from pathlib import Path

import workspace_sessions as ws


class BundleTests(unittest.TestCase):
    def test_local_bundles(self):
        spec = json.loads((ws.RESOURCES / "rspack.json").read_bytes())
        for version, deps in spec["profiles"].items():
            with self.subTest(version=version), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                src = Path.home() / ".vscode/extensions" / f"openai.chatgpt-{version}-win32-x64"
                if not src.exists():
                    self.skipTest("Local real package unavailable")
                source = ws.select_patch(src)
                assets = root / "webview/assets/async"
                assets.mkdir(parents=True)
                shutil.copyfile(src / "package.json", root / "package.json")
                for name in deps | spec["manager"] | spec["headers"]:
                    path = source.directory / name
                    if name in spec["headers"] and ws.sha(path.read_bytes()) != spec["headers"][name]:
                        path = source.state / name
                    shutil.copyfile(path, assets / name)
                patch = ws.select_patch(root, root / "state")
                before = patch.snapshot()
                self.assertEqual(patch.probe(), "compatible")
                self.assertEqual(patch.apply(), "installed-reload-required")
                self.assertEqual(patch.apply(), "already-installed")
                for name in spec["headers"]:
                    self.assertEqual((assets / name).read_bytes().count(b"vfRows()"), 2)
                patch.sidecar.write_bytes(b"edit")
                with self.assertRaises(ws.PatchError):
                    patch.rollback()
                self.assertEqual(patch.sidecar.read_bytes(), b"edit")
                patch.sidecar.unlink()
                self.assertEqual(patch.probe(), "interrupted")
                patch.rollback()
                self.assertEqual(before, patch.snapshot())
                package = json.loads((root / "package.json").read_bytes())
                package["version"] = "99.0.1"
                (root / "package.json").write_text(json.dumps(package))
                future = ws.select_patch(root, root / "future-state")
                self.assertEqual(future.probe(), "compatible")
                (assets / next(iter(deps))).write_bytes(b"unknown")
                with self.assertRaises(ws.PatchError):
                    future.apply()
                self.assertEqual(before, future.snapshot())
