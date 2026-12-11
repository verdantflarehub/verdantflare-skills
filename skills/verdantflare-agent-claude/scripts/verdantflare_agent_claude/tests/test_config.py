import json
import tempfile
import unittest
from pathlib import Path

from verdantflare_agent_claude.__main__ import load_config


class LoadConfigTests(unittest.TestCase):
    def write(self, data):
        tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
        json.dump(data, tmp)
        tmp.close()
        self.addCleanup(Path(tmp.name).unlink)
        return tmp.name

    def base(self):
        root = str(Path(tempfile.gettempdir()).resolve())
        return {"database": root + "/db.sqlite3", "claude_dir": root, "allowed_roots": ["*"]}

    def test_unpinned_config_is_valid(self):
        self.assertNotIn("claude", load_config(self.write(self.base())))

    def test_explicit_pins_must_be_absolute(self):
        for key in ("claude", "extension"):
            cfg = self.base()
            cfg[key] = "relative/path"
            with self.assertRaises(ValueError):
                load_config(self.write(cfg))


if __name__ == "__main__":
    unittest.main()
