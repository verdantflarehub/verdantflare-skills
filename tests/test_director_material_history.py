"""Review history must follow a fixed material and its explicit corrections."""
import hashlib
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"skills/verdantflare-director-drama/scripts"))
try:
    from project_review import prepare, render_event
    from review_history import history
finally:
    sys.path.pop(0)


def uid(i):
    return f"10000000-0000-7000-8000-{i:012x}"


def event(i, revision, media_id, **extra):
    return {"id": i, "kind": "human_decision", "scope": "second line", "source": "review reply",
            "purpose": "speech", "dimension": "delivery", "note": "play the take",
            "materials": [{"revision_id": revision, "file_id": media_id, "sha256": "a"*64}], **extra}


class ReviewHistoryTest(unittest.TestCase):
    def test_conclusion_and_quote_are_bound_before_adoption(self):
        decision = event("listen", uid(2), uid(5), decision="approved", quote="只用这一句")
        original, body = render_event(decision)
        self.assertIn("审核结论　approved", body)
        self.assertIn("用户原话　只用这一句", body)
        self.assertNotEqual(original, render_event(dict(decision, decision="changes_requested"))[0])
        with self.assertRaises(ValueError):
            render_event(dict(decision, kind="implementation"))
        with self.assertRaises(ValueError):
            render_event(dict(decision, decision="pending?"))

    def test_working_selection_can_replay_but_not_create_a_human_adoption(self):
        project, revision, material, commit = map(uid, range(1, 5))
        snapshot = {"project_id": project, "revision_id": revision,
                    "manifest": {"project_id": project, "files": []}}
        working = event("rough-cut", revision, material, kind="working_selection")
        self.assertIn("arguments", prepare(snapshot, working, commit, initial="# Review"))
        legacy = dict(working, decision="approved", adoption={
            "unit": "scene", "basis_sha256": "b"*64, "decision_sha256": "c"*64})
        marker, body = render_event(legacy)
        book = f"# Review\n{marker}\n{body}\n<!-- vf-review-end:rough-cut -->\n"
        self.assertEqual(prepare(snapshot, legacy, commit, initial=book)["state"], "already_recorded")
        with self.assertRaisesRegex(ValueError, "human decision"):
            prepare(snapshot, legacy, commit, initial="# Review")

    def test_legacy_record_requires_an_append_only_correction(self):
        project, revision, material, commit = map(uid, range(1, 5))
        snapshot = {"project_id": project, "revision_id": revision,
                    "manifest": {"project_id": project, "files": []}}
        original = event("take", revision, material)

        def append(item, initial):
            result = prepare(snapshot, item, commit, initial=initial)
            return result["arguments"]["changes"]["upsert_files"][0]["text"]

        marker, body = render_event(original)
        old_book = f"# Programme\n\n{marker}\n{body}\n<!-- vf-review-end:take -->\n"
        self.assertEqual(prepare(snapshot, original, commit, initial=old_book)["state"], "already_recorded")
        for missing in ({}, {"decision": "approved"}):
            with self.subTest(fields=tuple(missing)), self.assertRaisesRegex(ValueError, "original quote"):
                append(dict(original, **missing), "# Programme")
        open_reply = dict(original, quote="我想再听一次")
        self.assertNotIn("审核结论　", append(open_reply, "# Programme"))
        decision = dict(original, decision="changes_requested", quote="声音还要改")
        with self.assertRaisesRegex(ValueError, "original event has no recorded decision"):
            append(decision, old_book)
        correction = dict(decision, id="corrected", supersedes="take")
        with self.assertRaisesRegex(ValueError, "prior human decision missing"):
            append(dict(correction, supersedes="unknown"), old_book)
        corrected_book = append(correction, old_book)
        self.assertTrue(corrected_book.startswith(old_book))
        self.assertEqual(prepare(snapshot, correction, commit, initial=corrected_book)["state"], "already_recorded")
        with self.assertRaisesRegex(ValueError, "conflicts with existing content"):
            append(dict(correction, decision="approved"), corrected_book)

    def test_read_fixed_version_and_follow_a_correction_to_another_take(self):
        project, rev, other_rev, book, material, other_file = map(uid, range(1,7))
        version = {"version_id": uid(10)}
        book_ref = {"version_id": uid(11)}
        other_version = {"version_id": uid(12)}
        entries = [
            event("first", rev, material, decision="approved"),
            event("different-version-same-bytes", other_rev, material, decision="approved"),
            event("other-file", rev, other_file, decision="approved"),
            event("correction", other_rev, other_file, supersedes="first", decision="changes_requested"),
        ]
        pieces=[]
        for item in entries:
            opening, body=render_event(item)
            pieces.append(f"{opening}\n{body}\n<!-- vf-review-end:{item['id']} -->")
        text="\n\n".join(pieces)
        def call(name, args):
            if name == "project.open":
                revision = args.get("revision_id", rev)
                return {"project_id": project, "revision_id": revision, "manifest":{"files":[
                    {"file_id": book, "path": "project.review.md", "content_ref":book_ref},
                    {"file_id": material, "path":"test.wav", "content_ref":version if revision==rev else other_version}
                ]}}
            self.assertEqual(name,"artifact.read")
            if args["mode"]=="text":
                return {"text":text, "version":{**book_ref,"size":len(text.encode()),"sha256":hashlib.sha256(text.encode()).hexdigest()}}
            return {"version":{**version, "sha256":"a"*64}}
        result=history(call,project,material,rev)
        self.assertEqual([(r["event_id"],r["fixed_material"]) for r in result["records"]],
                         [("first",True),("correction",False)])

    def test_correction_recovers_only_its_own_ancestors(self):
        project, revision, book, original, middle, current, sibling = map(uid, range(1, 8))
        file_ids = [book, original, middle, current, sibling]
        files = [{"file_id": key, "path": "project.review.md" if key == book else key + ".wav",
                  "content_ref": {"version_id": uid(i + 20)}} for i, key in enumerate(file_ids)]
        entries = [
            event("initial", revision, original, quote="广播可用", decision="approved"),
            event("redirect", revision, middle, supersedes="initial"),
            event("independent-correction", revision, sibling, supersedes="initial"),
            event("actor", revision, current, supersedes="redirect", decision="changes_requested"),
        ]
        blocks = []
        for item in entries:
            marker, body = render_event(item)
            blocks.append(f"{marker}\n{body}\n<!-- vf-review-end:{item['id']} -->")
        document = "\n\n".join(blocks)

        def call(name, args):
            if name == "project.open":
                return {"project_id": project, "revision_id": revision, "manifest": {"files": files}}
            self.assertEqual(name, "artifact.read")
            version = dict(args["content_ref"], sha256="a" * 64)
            if args["mode"] == "text":
                data = document.encode()
                version.update(size=len(data), sha256=hashlib.sha256(data).hexdigest())
                return {"text": document, "version": version}
            return {"version": version}

        found = history(call, project, current, revision)
        self.assertEqual([row["event_id"] for row in found["records"]], ["actor"])
        self.assertEqual([row["event_id"] for row in found["prior_records"]], ["initial", "redirect"])
        self.assertIn("广播可用", found["prior_records"][0]["record"])
        self.assertEqual(found["records"][0]["kind"], "human_decision")
        self.assertEqual(found["records"][0]["superseded_by"], [])
        self.assertEqual(found["prior_records"][1]["superseded_by"], ["actor"])
        document = document.rsplit("\n", 1)[0]
        partial = history(call, project, current, revision)
        self.assertEqual(partial["legacy_implementation_notes"], [])
        old_implementation = event("old-note", revision, current, kind="implementation")
        header, body = render_event(old_implementation)
        document = header + "\n" + body
        notes = history(call, project, current, revision)
        self.assertEqual(notes["records"], [])
        self.assertEqual([note["record"] for note in notes["legacy_implementation_notes"]], [body])
        self.assertEqual(history(call, project, original, revision)["legacy_implementation_notes"], [])
        document = document.replace("play the take", "changed note")
        self.assertEqual(history(call, project, current, revision)["legacy_implementation_notes"], [])
        self.assertEqual(partial["incomplete_events"], ["actor"])
        self.assertEqual(partial["records"], [])
        self.assertEqual(partial["prior_records"], [])
