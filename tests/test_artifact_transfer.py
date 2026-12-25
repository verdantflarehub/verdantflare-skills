"""Run the same scenarios from a checkout or an isolated installed scripts directory."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock

if __name__ == "__main__" and len(sys.argv) == 2 and Path(sys.argv[1]).is_dir():
    scripts = Path(sys.argv.pop()).resolve()
else:
    scripts = Path(__file__).resolve().parents[1] / "skills/_shared"
sys.path.insert(0, str(scripts))
import artifact_reuse as client

PID, REV, VER, UP, LOGICAL = (f"01900000-0000-7000-8000-{index:012d}" for index in range(1, 6))
FIXED = "vfa1_" + VER
DATA = b"test media"
SHA = hashlib.sha256(DATA).hexdigest()
HIT = dict(status="hit", artifact_id=FIXED, mime="video/mp4", sha256=SHA, size=len(DATA))
PREP = dict(status="prepared", upload_id=UP, content_path=f"/v2/artifacts/uploads/{UP}/content")
BASE = f"/v2/artifacts/{VER}/content?store_id={UP}&artifact_id={LOGICAL}&"
TARGET = BASE + f"project_id={PID}&project_revision_id={REV}"


class TransferTests(unittest.TestCase):
    def setUp(self):
        self.assertEqual(Path(client.__file__).resolve().parent, scripts)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.path = self.folder / "a.mp4"
        self.put = Mock()
        self.call = Mock()

    def resolve(self, path=None):
        return client.resolve(self.call, PID, path=path or self.path, put=self.put,
                              write_id=lambda sha: client.import_write_id(self.folder, PID, sha, HIT["mime"]),
                              mime=HIT["mime"])

    def test_concurrent_renames_one_transfer(self):
        paths = [self.folder / f"{i}.mp4" for i in range(5)]
        for path in paths:
            path.write_bytes(DATA)
        committed = False

        def gateway(name, args):
            nonlocal committed
            if name == "artifact.lookup":
                return HIT if committed else {"status": "miss"}
            if args["mode"] == "prepare_media":
                time.sleep(.04)
                return PREP
            committed = True
            return HIT

        self.call.side_effect = gateway
        with ThreadPoolExecutor(max_workers=5) as pool:
            results = list(pool.map(self.resolve, paths))
        self.assertEqual(results, [client.receipt(HIT)] * len(paths))
        self.put.assert_called_once()
        self.assertTrue(all(client.read_sidecar(p) == results[0] for p in paths))

    def test_lost_put_and_recovery_after_rename(self):
        self.path.write_bytes(DATA)
        self.call.side_effect = [{"status": "miss"}, PREP, {"status": "miss"},
                                 {"status": "ready", "upload_id": UP}, HIT]
        self.put.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            self.resolve()
        renamed = self.path.rename(self.folder / "renamed.mp4")
        self.assertEqual(self.resolve(renamed), client.receipt(HIT))
        writes = [args["write_id"] for (_, args), _ in self.call.call_args_list if "write_id" in args]
        self.assertEqual(len(writes), 2)
        self.assertEqual(writes[0], writes[1])
        self.assertNotEqual(client.import_write_id(self.folder, None, SHA, HIT["mime"], world_draft_id=PID),
                            writes[0])
        self.put.assert_called_once()

    def test_expired_recent_window_and_missing_capability(self):
        self.path.write_bytes(DATA)
        self.call.side_effect = [{"status": "miss"}, HIT]
        self.assertEqual(self.resolve(), client.receipt(HIT))
        self.put.assert_not_called()
        self.call.reset_mock()
        self.call.side_effect = [PermissionError()]
        with self.assertRaises(PermissionError):
            self.resolve()
        self.call.assert_called_once_with("artifact.lookup", dict(project_id=PID, artifact_id=FIXED))
        with self.assertRaises(client.ReuseError):
            client.resolve(None, PID, path=self.path)
        self.put.assert_not_called()

    def test_invalid_receipts_and_confirmations(self):
        self.path.write_bytes(DATA)
        for bad in [dict(HIT, mime="audio/wav"), dict(HIT, size=True), dict(HIT, content_path=TARGET),
                    dict(HIT, sha256="0"*64), {"status": "ambiguous"}]:
            self.call.return_value = bad
            with self.assertRaises(client.ReuseError):
                self.resolve()
        with self.assertRaises(client.ReuseError):
            client.resolve(self.call, PID, path=self.path, confirmed_sha256="0"*64)
        self.put.assert_not_called()
        self.assertFalse(client.sidecar(self.path).exists())
        client.sidecar(self.path).write_text('{"size":1,"size":2}')
        self.call.reset_mock()
        with self.assertRaises(client.ReuseError):
            self.resolve()
        self.call.assert_not_called()

    def test_changed_while_waiting_and_corrupt_journal(self):
        self.path.write_bytes(DATA)
        client.import_write_id(self.folder, PID, SHA, HIT["mime"])
        journal, = self.folder.glob("station-*.json")
        journal.write_text('{"write_id":"wrong"}')
        self.call.return_value = {"status": "miss"}
        with self.assertRaises(client.ReuseError):
            self.resolve()
        self.assertEqual(self.call.call_count, 1)
        self.assertEqual(journal.read_text(), '{"write_id":"wrong"}')

        def changed(name, args):
            if name == "artifact.lookup":
                return {"status": "miss"}
            self.path.write_bytes(b"edited")
            return PREP

        self.call.side_effect = changed
        with self.assertRaises(client.ReuseError):
            client.resolve(self.call, PID, path=self.path, write_id=UP, mime=HIT["mime"], put=self.put)
        self.put.assert_not_called()

    def test_draft_only(self):
        self.path.write_bytes(DATA)
        self.call.side_effect = [{"status": "miss"}, PREP, HIT]
        client.resolve(self.call, world_draft_id=PID, path=self.path, mime=HIT["mime"],
                       write_id=UP, put=self.put)
        for (_, args), _ in self.call.call_args_list:
            self.assertEqual(args["world_draft_id"], PID)
            self.assertNotIn("project_id", args)
        with self.assertRaises(client.ReuseError):
            client.resolve(self.call, PID, world_draft_id=PID, artifact_id=FIXED)

    def test_pair_repair_and_scope(self):
        get = Mock(side_effect=lambda path, stream, size: stream.write(DATA))
        for draft in (True, False):
            scope = (dict(world_draft_id=PID, world_draft_revision_id=REV) if draft
                     else dict(project_id=PID, revision_id=REV))
            target = BASE + f"world_draft_id={PID}&world_draft_revision_id={REV}" if draft else TARGET
            dest = self.folder / f"{draft}.mp4"
            self.call.return_value = dict(HIT, content_path=target)
            result = client.download(self.call, get, dest, FIXED, **scope)
            self.call.assert_called_with("artifact.read", dict(scope, mode="download", artifact_id=FIXED))
            self.assertEqual(result["artifact_id"], FIXED)
            self.assertEqual(result["path"].read_bytes(), DATA)
            result["sidecar"].unlink()
            client.download(self.call, None, dest, FIXED, **scope)
            self.assertEqual(json.loads(result["sidecar"].read_bytes()), client.receipt(HIT))
        self.assertEqual(get.call_count, 2)

    def test_reject_wrong_paths_before_get(self):
        get = Mock()
        for target in ("https://invalid" + TARGET, TARGET + "#x", TARGET + "&project_id=" + PID,
                       TARGET.replace(REV, UP), TARGET.replace(VER, UP), TARGET.replace("project_id", "world_draft_id"),
                       TARGET.replace("store_id", "store%5fid"), TARGET.split("?")[0]):
            self.call.return_value = dict(HIT, content_path=target)
            with self.assertRaises(client.ReuseError):
                client.download(self.call, get, self.path, FIXED, project_id=PID, revision_id=REV)
        get.assert_not_called()
        self.assertFalse(self.path.exists())


if __name__ == "__main__":
    unittest.main()
