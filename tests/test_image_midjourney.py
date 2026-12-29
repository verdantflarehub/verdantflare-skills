import argparse
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/verdantflare-atomic-image/scripts"))
import image_client


class MidjourneyClientTests(unittest.TestCase):
    def setUp(self):
        records = patch.object(image_client, "record_outputs")
        records.start()
        self.addCleanup(records.stop)

        lookup = patch.object(image_client, "verify_images")
        lookup.start()
        self.addCleanup(lookup.stop)

    PROJECT_ID = "0199c6d3-6d00-7a21-8b4c-123456789abc"

    def test_edit_ignores_obsolete_queue_overrides(self):
        defaults = argparse.Namespace(project_id=self.PROJECT_ID, engine="midjourney",
                                      model="midjourney-v8.2", timeout=60, speed="fast")
        item = dict(prompt="lighting", source_artifact_id="vfa1_01900000-0000-7000-8000-000000000002",
                    speed="relax", idempotency_key="test")
        args = image_client._build_batch_item_args(defaults, item, 0)
        self.assertFalse(hasattr(args, "speed"))
        args.wait = False
        args.speed = "turbo"  # Older callers may still construct this namespace.
        with (patch.object(image_client, "load_config", return_value=("https://studio.invalid/mcp", "fixture")),
              patch.object(image_client, "call_mcp_tool", return_value={"task_id": "test", "status": "queued"}) as call):
            self.assertEqual(image_client.cmd_generate(args), 0)
        tool, payload = call.call_args.args[2:4]
        self.assertEqual(tool, "image.edit")
        self.assertNotIn("speed", payload)

    def test_prompt_cannot_override_studio_queue(self):
        for flag in ("--fast", "--relax", "--turbo", "--speed=fast", "--speed relax"):
            with self.subTest(flag=flag), self.assertRaisesRegex(image_client.ImageClientError, "Studio"):
                image_client._normalize_mj_prompt_and_flags("rain " + flag, "midjourney-v8.2", False, False)

    def submit(self, engine, model):
        args = argparse.Namespace(prompt="square", engine=engine, model=model, aspect_ratio="1:1", resolution=None,
            quality=None, background="auto", project_id=self.PROJECT_ID,
            idempotency_key="test", wait=False, output="", channel_account_id="default")
        with patch.object(image_client, "load_config", return_value=("https://studio.invalid/mcp", "fixture")), patch.object(image_client, "call_mcp_tool", return_value={"task_id": "test", "status": "queued"}) as call:
            self.assertEqual(image_client.cmd_generate(args), 0)
        return call.call_args.args[3]

    def test_v9_cli_leaves_speed_to_channel_with_negative_prompt(self):
        argv = ["image_client", "generate", "--project-id", self.PROJECT_ID,
                "--engine", "midjourney", "--model", "midjourney-v9",
                "--prompt", "sunrise", "--negative-prompt", "text, watermark",
                "--aspect-ratio", "16:9", "--stylize", "250", "--raw"]
        with (patch.object(sys, "argv", argv),
              patch.object(image_client, "load_config", return_value=("https://studio.invalid/mcp", "fixture")),
              patch.object(image_client, "call_mcp_tool", return_value={"task_id": "t1", "status": "queued"}) as call):
            self.assertEqual(image_client.main(), 0)
        tool, args = call.call_args.args[2:4]
        self.assertEqual(tool, "image.create")
        self.assertEqual((args["engine"], args["model"]), ("midjourney", "midjourney-v9"))
        self.assertEqual(args["negative_prompt"], "text, watermark")
        self.assertEqual((args["aspect_ratio"], args["stylize"], args["raw"]), ("16:9", 250, True))
        self.assertNotIn("speed", args)

    def test_select_preflight_and_arguments(self):
        argv = ["image_client", "generate", "--engine", "midjourney", "--project-id", self.PROJECT_ID,
                "--prompt", "match", "--source-artifact-id", "vfa1_01900000-0000-7000-8000-000000000015", "--ref-artifact-id", "vfa1_01900000-0000-7000-8000-000000000013"]
        caps = {"engines": [{"engine": "midjourney", "model_catalog": [
            {"model_id": "midjourney-v8.2", "reference_selection": "validation_only"}]}]}
        result = {"task_id": "fixture", "status": "queued"}
        with (patch.object(image_client, "load_config", return_value=("https://studio.invalid/mcp", "fixture")),
              patch.object(image_client, "call_mcp_tool", side_effect=[{}, caps, result, result]) as call,
              patch.object(image_client, "upload_artifact_file") as upload):
            with patch.object(sys, "argv", argv + ["--mask-artifact-id", "vfa1_01900000-0000-7000-8000-000000000014"]):
                with self.assertRaises(image_client.ImageClientError):
                    image_client.main()
                self.assertEqual(call.call_count, 1)
                self.assertEqual(image_client.main(), 0)
                tool, args = call.call_args.args[2:4]
                self.assertEqual(tool, "image.inpaint")
                self.assertEqual(args["mask_artifact_id"], "vfa1_01900000-0000-7000-8000-000000000014")
                self.assertEqual(args["reference_artifact_ids"], ["vfa1_01900000-0000-7000-8000-000000000013"])
                self.assertEqual(args["model"], "midjourney-v8.2")
                self.assertNotIn("aspect_ratio", args)
            with patch.object(sys, "argv", argv + ["--edit-add"]):
                self.assertEqual(image_client.main(), 0)
                self.assertEqual(call.call_args.args[2], "image.edit")
                self.assertTrue(call.call_args.args[3]["edit_add"])
            upload.assert_not_called()

    def test_selection_binary_and_face_guard(self):
        from mj_selection import build, region
        from PIL import Image
        from types import SimpleNamespace
        with self.assertRaises(ValueError):
            region((128, 128), [], "features")
        with self.assertRaises(ValueError):
            region((128, 128), [[], []], "face")
        points = [SimpleNamespace(x=.5, y=.5) for _ in range(478)]
        with self.assertRaises(ValueError):
            region((128, 128), [points], "face")
        with tempfile.TemporaryDirectory() as tmp:
            src, raw, dest = [Path(tmp) / (name + ".png") for name in ("source", "vfa1_01900000-0000-7000-8000-000000000014", "out")]
            Image.new("RGB", (10, 10)).save(src)
            for color in [0, 1, 255]:
                Image.new("L", (10, 10), color).save(raw)
                with self.assertRaises(ValueError):
                    build(src, dest, None, custom=raw)
            mask = Image.new("L", (10, 10))
            mask.putpixel((4, 6), 255)
            mask.save(raw)
            build(src, dest, None, custom=raw)
            with Image.open(dest) as saved:
                self.assertEqual(saved.getbbox(), (4, 6, 5, 7))
            with self.assertRaises(FileExistsError):
                build(src, dest, None, custom=raw)

    def test_explicit_membership_channel(self):
        args = self.submit("midjourney", "midjourney-v8.2")
        self.assertEqual(args["engine"], "midjourney")
        self.assertEqual(args["channel_account_id"], "default")
        self.assertNotIn("resolution", args)
        self.assertNotIn("speed", args)

    def test_generate_rejects_obsolete_budget_controls_before_submission(self):
        for key, value in (("budget_limit", "1.5"), ("budget_limit", None), ("budget_unit", "gpu_minutes")):
            args = argparse.Namespace(engine="midjourney", model="midjourney-v8.2", **{key: value})
            with (self.subTest(key=key, value=value), patch.object(image_client, "load_config") as config,
                  patch.object(image_client, "call_mcp_tool") as call):
                with self.assertRaisesRegex(image_client.ImageClientError, rf"^unsupported_parameter: {key}\. Execution accepts no budget controls\.$"):
                    image_client.cmd_generate(args)
                config.assert_not_called()
                call.assert_not_called()

    def test_default_models_keep_apimart(self):
        for model in ("midjourney-v9", "midjourney-v8.2", "midjourney-niji-8"):
            self.assertEqual(self.submit(None, model)["engine"], "apimart")
        self.assertEqual(self.submit("apimart", "")["model"], "midjourney-v8.2")
        self.assertEqual(self.submit("midjourney", "")["model"], "midjourney-v9")

    def test_membership_does_not_invent_currency_budget(self):
        args = self.submit("midjourney", "midjourney-v8.2")
        self.assertNotIn("budget_limit", args)
        self.assertNotIn("budget_unit", args)

    def test_cli_mj_v82_four_ref_edit_and_full_params(self):
        argv = [
            "image_client", "generate",
            "--project-id", self.PROJECT_ID,
            "--model", "midjourney-v8.2",
            "--prompt", "boy from first image riding firecracker in cosmic storm",
            "--aspect-ratio", "16:9",
            "--source-artifact-id", "vfa1_01900000-0000-7000-8000-000000000007",
            "--ref-artifact-id", "vfa1_01900000-0000-7000-8000-000000000012",
            "--ref-artifact-id", "vfa1_01900000-0000-7000-8000-000000000011",
            "--ref-artifact-id", "vfa1_01900000-0000-7000-8000-000000000010",
            "--sref", "1234567890 random",
            "--sw", "250",
            "--weird", "120",
            "--personalize", "mood_vf_01",
            "--negative-prompt", "watermark, text",
            "--raw",
            "--hd",
        ]
        with patch.object(sys, "argv", argv), \
                patch.object(image_client, "load_config", return_value=("https://studio.invalid/mcp", "fixture")), \
                patch.object(image_client, "call_mcp_tool", return_value={"task_id": "t1", "status": "queued"}) as call:
            self.assertEqual(image_client.main(), 0)
        tool_name, mcp_args = call.call_args.args[2:4]
        self.assertEqual(tool_name, "image.edit")
        self.assertEqual(mcp_args["engine"], "apimart")
        self.assertEqual(mcp_args["model"], "midjourney-v8.2")
        self.assertEqual(mcp_args["source_artifact_id"], "vfa1_01900000-0000-7000-8000-000000000007")
        self.assertEqual(mcp_args["reference_artifact_ids"], ["vfa1_01900000-0000-7000-8000-000000000012", "vfa1_01900000-0000-7000-8000-000000000011", "vfa1_01900000-0000-7000-8000-000000000010"])
        self.assertTrue(mcp_args["raw"])
        self.assertTrue(mcp_args["hd"])
        self.assertEqual(mcp_args["sref"], "1234567890 random")
        self.assertEqual(mcp_args["sw"], 250)
        self.assertEqual(mcp_args["weird"], 120)
        self.assertEqual(mcp_args["personalize"], "mood_vf_01")
        self.assertEqual(mcp_args["negative_prompt"], "watermark, text")

    def test_inline_style_raw_and_hd_auto_normalized(self):
        argv = [
            "image_client", "generate",
            "--project-id", self.PROJECT_ID,
            "--model", "midjourney-v8.2",
            "--source-artifact-id", "vfa1_01900000-0000-7000-8000-000000000008",
            "--prompt", "cinematic rim light portrait --style raw --hd",
        ]
        with patch.object(sys, "argv", argv), \
                patch.object(image_client, "load_config", return_value=("https://studio.invalid/mcp", "fixture")), \
                patch.object(image_client, "call_mcp_tool", return_value={"task_id": "t2", "status": "queued"}) as call:
            self.assertEqual(image_client.main(), 0)
        tool_name, mcp_args = call.call_args.args[2:4]
        self.assertEqual(tool_name, "image.edit")
        self.assertEqual(mcp_args["prompt"], "cinematic rim light portrait")
        self.assertTrue(mcp_args["raw"])
        self.assertTrue(mcp_args["hd"])

    def test_promotes_first_ref_artifact_and_rejects_over_four_refs(self):
        argv_promote = [
            "image_client", "generate",
            "--project-id", self.PROJECT_ID,
            "--model", "midjourney-v8.2",
            "--prompt", "combine character and stage",
            "--ref-artifact-id", "vfa1_01900000-0000-7000-8000-000000000001",
            "--ref-artifact-id", "vfa1_01900000-0000-7000-8000-000000000003",
        ]
        with patch.object(sys, "argv", argv_promote), \
                patch.object(image_client, "load_config", return_value=("https://studio.invalid/mcp", "fixture")), \
                patch.object(image_client, "call_mcp_tool", return_value={"task_id": "t3", "status": "queued"}) as call:
            self.assertEqual(image_client.main(), 0)
        tool_name, mcp_args = call.call_args.args[2:4]
        self.assertEqual(tool_name, "image.edit")
        self.assertEqual(mcp_args["source_artifact_id"], "vfa1_01900000-0000-7000-8000-000000000001")
        self.assertEqual(mcp_args["reference_artifact_ids"], ["vfa1_01900000-0000-7000-8000-000000000003"])

        argv_over = [
            "image_client", "generate",
            "--project-id", self.PROJECT_ID,
            "--model", "midjourney-v8.2",
            "--prompt", "five refs",
            "--source-artifact-id", "vfa1_01900000-0000-7000-8000-000000000001",
            "--ref-artifact-id", "vfa1_01900000-0000-7000-8000-000000000003",
            "--ref-artifact-id", "vfa1_01900000-0000-7000-8000-000000000004",
            "--ref-artifact-id", "vfa1_01900000-0000-7000-8000-000000000005",
            "--ref-artifact-id", "vfa1_01900000-0000-7000-8000-000000000006",
        ]
        with patch.object(sys, "argv", argv_over), \
                patch.object(image_client, "load_config", return_value=("https://studio.invalid/mcp", "fixture")):
            with self.assertRaises(image_client.ImageClientError):
                image_client.main()

    def test_generate_batch_cli_forwards_mj_style_and_flags(self):
        captured = []

        def fake_call(base_url, token, name, arguments, timeout=60.0):
            if name in ("image.create", "image.edit"):
                captured.append((name, dict(arguments)))
                return {"task_id": "tb-1", "status": "completed", "artifact_id": "vfa1_01900000-0000-7000-8000-000000000009"}
            if name == "image.wait":
                return {
                    "task_id": "tb-1",
                    "status": "completed",
                    "timed_out": False,
                    "artifact_id": "vfa1_01900000-0000-7000-8000-000000000009",
                    "result": {"task_id": "tb-1", "outputs": [dict(artifact_id="vfa1_01900000-0000-7000-8000-000000000009", sha256="a"*64, size_bytes=42)], "artifact_id": "vfa1_01900000-0000-7000-8000-000000000009"},
                }
            raise AssertionError(f"Unexpected tool: {name}")

        with tempfile.TemporaryDirectory() as tmp:
            manifest = Path(tmp) / "mj_batch.json"
            manifest.write_text(
                json.dumps([{"prompt": "neon concert stage", "idempotency_key": "k1"}]),
                encoding="utf-8",
            )
            argv = [
                "image_client", "generate-batch",
                "--project-id", self.PROJECT_ID,
                "--manifest", str(manifest),
                "--model", "midjourney-v8.2",
                "--sref", "987654321",
                "--sw", "300",
                "--stylize", "250",
                "--raw",
                "--hd",
            ]
            with patch.object(sys, "argv", argv), \
                    patch.object(image_client, "load_config", return_value=("https://studio.invalid/mcp", "fixture")), \
                    patch.object(image_client, "call_mcp_tool", side_effect=fake_call):
                self.assertEqual(image_client.main(), 0)

        self.assertEqual(len(captured), 1)
        tool_name, mcp_args = captured[0]
        self.assertEqual(tool_name, "image.create")
        self.assertNotIn("speed", mcp_args)
        self.assertEqual(mcp_args["sref"], "987654321")
        self.assertEqual(mcp_args["sw"], 300)
        self.assertEqual(mcp_args["stylize"], 250)
        self.assertTrue(mcp_args["raw"])
        self.assertTrue(mcp_args["hd"])

    def test_v9_thinking_cli_inline_and_legacy_guardrail(self):
        argv_v9 = [
            "image_client", "generate",
            "--project-id", self.PROJECT_ID,
            "--model", "midjourney-v9",
            "--prompt", "retro-futuristic clockwork diagram --style raw --thinking",
            "--hd",
        ]
        with patch.object(sys, "argv", argv_v9), \
                patch.object(image_client, "load_config", return_value=("https://studio.invalid/mcp", "fixture")), \
                patch.object(image_client, "call_mcp_tool", return_value={"task_id": "tv9", "status": "queued"}) as call:
            self.assertEqual(image_client.main(), 0)
        tool_name, mcp_args = call.call_args.args[2:4]
        self.assertEqual(tool_name, "image.create")
        self.assertEqual(mcp_args["engine"], "apimart")
        self.assertEqual(mcp_args["model"], "midjourney-v9")
        self.assertEqual(mcp_args["prompt"], "retro-futuristic clockwork diagram")
        self.assertTrue(mcp_args["raw"])
        self.assertTrue(mcp_args["hd"])
        self.assertTrue(mcp_args["thinking"])

        argv_member_v9 = [
            "image_client", "generate",
            "--project-id", self.PROJECT_ID,
            "--engine", "midjourney",
            "--model", "midjourney-v9",
            "--thinking",
            "--raw",
            "--prompt", "epic stadium laser show",
        ]
        with patch.object(sys, "argv", argv_member_v9), \
                patch.object(image_client, "load_config", return_value=("https://studio.invalid/mcp", "fixture")), \
                patch.object(image_client, "call_mcp_tool", return_value={"task_id": "tmv9", "status": "queued"}) as call_m:
            self.assertEqual(image_client.main(), 0)
        _, m_args = call_m.call_args.args[2:4]
        self.assertEqual(m_args["engine"], "midjourney")
        self.assertEqual(m_args["model"], "midjourney-v9")
        self.assertTrue(m_args["thinking"])
        self.assertTrue(m_args["raw"])

        argv_bad_v82 = [
            "image_client", "generate",
            "--project-id", self.PROJECT_ID,
            "--model", "midjourney-v8.2",
            "--thinking",
            "--prompt", "legacy model should reject thinking",
        ]
        with patch.object(sys, "argv", argv_bad_v82), \
                patch.object(image_client, "load_config", return_value=("https://studio.invalid/mcp", "fixture")):
            with self.assertRaises(image_client.ImageClientError):
                image_client.main()

        # Edit without --model defaults to midjourney-v8.2; explicit --model midjourney-v9 on Edit is rejected
        argv_auto_edit = [
            "image_client", "generate",
            "--project-id", self.PROJECT_ID,
            "--engine", "apimart",
            "--source-artifact-id", "vfa1_01900000-0000-7000-8000-000000000008",
            "--prompt", "add warm sunset rim light",
        ]
        with patch.object(sys, "argv", argv_auto_edit), \
                patch.object(image_client, "load_config", return_value=("https://studio.invalid/mcp", "fixture")), \
                patch.object(image_client, "call_mcp_tool", return_value={"task_id": "tedit", "status": "queued"}) as call_edit:
            self.assertEqual(image_client.main(), 0)
        edit_tool, edit_args = call_edit.call_args.args[2:4]
        self.assertEqual(edit_tool, "image.edit")
        self.assertEqual(edit_args["model"], "midjourney-v8.2")

        argv_bad_v9_edit = [
            "image_client", "generate",
            "--project-id", self.PROJECT_ID,
            "--model", "midjourney-v9",
            "--source-artifact-id", "vfa1_01900000-0000-7000-8000-000000000008",
            "--prompt", "v9 has no native edit model",
        ]
        with patch.object(sys, "argv", argv_bad_v9_edit), \
                patch.object(image_client, "load_config", return_value=("https://studio.invalid/mcp", "fixture")):
            with self.assertRaises(image_client.ImageClientError):
                image_client.main()


class EditComparisonTests(unittest.TestCase):
    def setUp(self):
        records = patch.object(image_client, "record_outputs")
        records.start()
        self.addCleanup(records.stop)

    def test_outside_and_inside(self):
        from PIL import Image
        from mj_compare import compare
        source = Image.new("RGB", (3, 1))
        mask = Image.frombytes("L", source.size, bytes([0, 0, 255]))
        candidate = source.copy()
        candidate.putpixel((1, 0), (0, 0, 3))
        candidate.putpixel((2, 0), (6, 3, 0))
        result = compare(source, mask, candidate)
        self.assertEqual(result["outside"]["fraction"], 0.5)
        self.assertEqual(result["outside"]["rgb_mae"], 0.5)
        self.assertEqual(result["inside"]["rgb_mae"], 3)
        self.assertEqual(result["status"], "review_required")

    def test_reject_wrong_frame_and_mask(self):
        from PIL import Image
        from mj_compare import compare
        source = Image.new("RGB", (2, 1))
        mask = Image.frombytes("L", source.size, bytes([0, 255]))
        result = compare(source, mask, Image.new("RGB", (1, 1)))
        self.assertEqual(result["status"], "size_mismatch")
        self.assertNotIn("outside", result)
        with self.assertRaises(ValueError):
            compare(source, Image.new("L", source.size), source)


if __name__ == "__main__":
    unittest.main()
