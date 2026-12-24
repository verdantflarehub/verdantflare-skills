import unittest
from unittest.mock import Mock
from scene_publish import register_scene


class TestSceneCover(unittest.TestCase):
    def setUp(self):
        self.invoke = Mock()
        self.cover = dict(file_id="c", role="thumbnail", path="set/thumbnail.png",
                          content_ref=dict(version_id="v1", sha256="aaa"))
        self.texture = dict(file_id="t", role="output", path="set/indirect.png",
                            content_ref=dict(version_id="v2", sha256="bbb"))
        self.head = dict(revision_id="r", manifest=dict(files=[self.texture, self.cover]))
        self.req = dict(asset_type="scene", source_revision_id="r", file_ids=["t", "c"])

    def reject(self):
        with self.assertRaises(ValueError):
            register_scene(self.invoke, self.head, self.req)
        self.invoke.assert_not_called()

    def test_valid(self):
        register_scene(self.invoke, self.head, self.req)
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
