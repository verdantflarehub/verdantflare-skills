import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from verdantflare_agent_grok.backend import resolve_afkpilot_extension


class ExtensionDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.ext_root = self.home / ".vscode" / "extensions"
        self.ext_root.mkdir(parents=True)
        self.patch = mock.patch("pathlib.Path.home", return_value=self.home)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def make_ext(self, version, age):
        d = self.ext_root / f"pawelhuryn.grok-vscode-phuryn-{version}"
        d.mkdir()
        (d / "package.json").write_text(json.dumps({"version": version}), encoding="utf-8")
        stamp = time.time() - age
        os.utime(d, (stamp, stamp))
        return d

    def test_unpinned_uses_newest(self):
        self.make_ext("4.15.8", 100)
        newest = self.make_ext("4.17.32", 10)
        self.assertEqual(resolve_afkpilot_extension(None), newest.resolve())

    def test_stale_pin_falls_back_to_newest(self):
        newest = self.make_ext("4.17.32", 10)
        stale = str(self.ext_root / "pawelhuryn.grok-vscode-phuryn-4.15.8")
        self.assertEqual(resolve_afkpilot_extension(stale), newest.resolve())

    def test_none_installed(self):
        self.assertIsNone(resolve_afkpilot_extension(None))


if __name__ == "__main__":
    unittest.main()
