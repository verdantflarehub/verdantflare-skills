import unittest
from unittest.mock import Mock
from tempfile import TemporaryDirectory
from pathlib import Path
from scene_publish import register_scene


class TestSceneCover(unittest.TestCase):
    def setUp(self):
        self.invoke = Mock()
        self.cover = dict(file_id="c", role="thumbnail", path="sets/demo/thumbnail.png",
                          content_ref=dict(version_id="v1", sha256="aaa"))
        self.texture = dict(file_id="t", role="output", path="sets/demo/indirect.png",
                            content_ref=dict(version_id="v2", sha256="bbb"))
        self.head = dict(revision_id="r", manifest=dict(files=[self.texture, self.cover]))
        self.req = dict(asset_type="scene", source_revision_id="r", file_ids=["t", "c"])

        self.package = dict(title="两居室实景复刻", cameras=[dict(id="a", label="厨房", thumbnail="cameras/thumb-a.png")],
                            files=[dict(path="cameras/thumb-a.png", mime="image/png")])
        for key, path in (("m", "set.json"), ("p", "cameras/a.jpg"), ("s", "cameras/thumb-a.png")):
            self.head["manifest"]["files"].append(dict(file_id=key, path="sets/demo/"+path,
                role="set_package" if key == "m" else "reference"))
            self.req["file_ids"].append(key)
        self.invoke.return_value = dict(asset_version_id="rev")
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name)
        self.locator = Mock()
        self.locator.page.url = "https://example.test/"
        self.locator.page.screenshot.side_effect = [b"\x89PNG\r\n\x1a\n"+bytes([i]) for i in range(3)]

    def run_gate(self):
        register_scene(self.invoke, self.head, self.req, self.package, lambda *_: self.locator, self.out)

    def test_missing_images(self):
        for key in ("s", "p"):
            self.req["file_ids"].remove(key)
            self.reject()
            self.req["file_ids"].append(key)
        self.package["files"].clear()
        self.reject()

    def test_directory(self):
        self.head["manifest"]["files"][2]["path"] = "blender/approved/set.json"
        self.reject()

    def test_labels(self):
        self.package["cameras"][0]["label"] = "cam_002"
        self.reject()
        self.package["cameras"][0]["label"] = "厨房"
        self.package["title"] = "untitled"
        self.reject()

    def test_failed_capture(self):
        self.locator.page.screenshot.side_effect = RuntimeError("Viewer unavailable")
        with self.assertRaises(RuntimeError):
            self.run_gate()
        self.assertTrue((self.out/"rev/receipt.json").exists())

    def reject(self):
        with self.assertRaises(ValueError):
            self.run_gate()
        self.invoke.assert_not_called()

    def test_valid(self):
        self.run_gate()
        self.assertEqual({p.stem for p in (self.out/"rev").glob("*.png")}, {"list", "detail", "viewer"})
        self.invoke.assert_called_once_with("world.register", **self.req)

    def test_unselected(self):
        self.req["file_ids"] = ["t"]
        self.reject()

    def test_texture(self):
        for path in ("indirect.png", "albedo.jpg", "Textures/thumbnail.png", "cover.exr"):
            self.cover["path"] = path
            self.reject()

    def test_duplicate_role(self):
        self.texture["role"] = "thumbnail"
        self.reject()

    def test_renamed(self):
        self.cover["content_ref"] = dict(version_id="v2")
        self.reject()
        self.cover["content_ref"] = dict(version_id="v3", sha256="bbb")
        self.reject()

    def test_stale(self):
        self.req["source_revision_id"] = "old"
        self.reject()
