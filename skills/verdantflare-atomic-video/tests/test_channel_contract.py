import io
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import video_client as client
from mcp_fixture import fal_inventory


class DynamicChannelTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.config = client.MCPConfig("https://studio.invalid/mcp", "test-token", Path(self.temp.name))
        self.inventory = fal_inventory()
        self.inventory["tools"].append("video.preflight")
        self.discovery = patch.object(client, "check_mcp_tools", return_value=self.inventory)
        self.discovery.start()
        self.addCleanup(self.discovery.stop)

    def args(self, *extra):
        return client.make_parser().parse_args(["generate", "--project-id", "demo", "--idempotency-key", "shot/v1", "--prompt", "boat", *extra])

    def submit(self, args):
        with patch.object(client, "call_mcp_tool", side_effect=[{"can_submit": True}, {"video_task_id": "video_task_" + "a" * 32}]) as calls:
            client.generate_mcp(self.config, args)
            self.assertEqual([c.args[1] for c in calls.call_args_list], ["video.preflight", "video.generate"])
            return calls.call_args_list[-1].args[2]

    def test_grok_first_frame_checks_resolved_ratio_before_create(self):
        self.inventory["capabilities"]["routes"].append({
            "route": "grok", "model": "grok-imagine-video", "configured": True,
            "duration_seconds": {"minimum": 1, "maximum": 15}, "resolutions": ["720p"],
            "aspect_ratios": ["16:9", "9:16"], "modes": ["image_to_video"],
            "reference_limits": {"images": 1, "videos": 0, "audios": 0}})
        args = self.args("--route", "grok", "--model", "grok-imagine-video", "--duration", "15",
                         "--resolution", "720p", "--image-ref", "vfa1_01900000-0000-7000-8000-000000000001=first_frame")
        for requested, resolved in [(None, "51:91"), ("9:16", "16:9"), ("9:16", None)]:
            args.ratio = requested
            quote = {"can_submit": True, "resolved_output": {"aspect_ratio": resolved}}
            with patch.object(client, "call_mcp_tool", return_value=quote) as calls:
                with self.assertRaisesRegex(client.ClientError, "aspect ratio"):
                    client.generate_mcp(self.config, args)
                self.assertEqual([c.args[1] for c in calls.call_args_list], ["video.preflight"])
        quote = {"can_submit": True, "resolved_output": {"aspect_ratio": "9:16", "mode": "image_to_video",
                 "duration_seconds": 15, "resolution": "720p"},
                 "reference_mapping": {"images": [{"artifact_id":"vfa1_01900000-0000-7000-8000-000000000001", "purpose":"first_frame"}]}}
        with patch.object(client, "call_mcp_tool", side_effect=[quote, {"video_task_id": "video_task_" + "a"*32}]) as calls:
            client.generate_mcp(self.config, args)
            self.assertEqual(calls.call_args_list[-1].args[2]["aspect_ratio"], "9:16")

    def test_google_flow_explicit_route_requires_preflight(self):
        self.inventory["capabilities"]["routes"].append({"route": "google-flow", "model": "veo-lite",
            "configured": True, "duration_seconds": {"minimum": 4, "maximum": 8}, "aspect_ratios": ["16:9"],
            "modes": ["text_to_video"], "reference_limits": {"images": 3, "videos": 0, "audios": 0}})
        args = self.args("--route", "google-flow", "--model", "veo-lite", "--duration", "4", "--budget-limit", "6")
        request = self.submit(args)
        self.assertEqual((request["route"], request["model"], request["budget_limit"]), ("google-flow", "veo-lite", "6"))
        self.inventory["tools"] = [tool for tool in self.inventory["tools"] if tool != "video.preflight"]
        args.idempotency_key = "scene/no-preflight"
        with self.assertRaisesRegex(client.ClientError, "video.preflight"):
            client.generate_mcp(self.config, args)

    def test_google_models_default_to_google_flow_over_google_ai_studio_and_support_upscale_and_video_editing(self):
        self.inventory["capabilities"]["routes"].extend([
            {"route": "google", "model": "omni-1.2-flash", "configured": True, "enabled": True,
             "duration_seconds": {"minimum": 3, "maximum": 15}, "aspect_ratios": ["16:9", "9:16"],
             "modes": ["text_to_video", "reference_to_video"], "reference_limits": {"images": 3, "videos": 0, "audios": 0}},
            {"route": "google-flow", "model": "omni-1.2-flash", "configured": True, "enabled": True,
             "duration_seconds": {"minimum": 3, "maximum": 15}, "aspect_ratios": ["16:9", "9:16"],
             "modes": ["text_to_video", "reference_to_video", "video_editing"],
             "reference_limits": {"images": 7, "videos": 1, "audios": 0},
             "parameter_schema": {"type": "object", "properties": {"upscale": {"type": "string", "enum": ["1080p"]}}}},
        ])
        args = self.args("--model", "omni-1.2-flash", "--duration", "4", "--ratio", "16:9", "--upscale", "1080p",
                         "--video-ref", "vfa1_01900000-0000-7000-8000-000000000002=source_video", "--image-ref", "vfa1_01900000-0000-7000-8000-000000000003=character")
        request = self.submit(args)
        self.assertEqual(request["route"], "google-flow")
        self.assertEqual(request["model"], "omni-1.2-flash")
        self.assertEqual(request["mode"], "video_editing")
        self.assertEqual(request["upscale"], "1080p")

    def test_fal_sd2_selects_second_model_and_sends_exact_budget(self):
        self.inventory["capabilities"]["routes"].append({"route": "fal", "model": "bytedance-seedance-2.0-reference-to-video",
            "configured": True, "duration_seconds": {"minimum": 4, "maximum": 15}, "aspect_ratios": ["21:9"],
            "resolutions": ["720p"], "reference_limits": {"images": 2, "videos": 1, "audios": 1}})
        request = self.submit(self.args("--route", "fal", "--model", "bytedance-seedance-2.0-reference-to-video",
            "--duration", "4", "--ratio", "21:9", "--resolution", "720p", "--image-ref", "vfa1_01900000-0000-7000-8000-000000000001=identity",
            "--budget-limit", "1.25", "--channel-account-id", "account_test"))
        self.assertEqual(request["aspect_ratio"], "21:9")
        self.assertEqual(request["budget_limit"], "1.25")
        self.assertEqual(request["channel_account_id"], "account_test")

    def google(self):
        self.inventory["capabilities"]["routes"] = [{"route": "google", "model": "omni-stable",
            "models": ["omni-preview"], "configured": True, "enabled": True,
            "modes": ["text_to_video", "image_to_video"], "duration_seconds": {"values": [4, 6, 8]},
            "aspect_ratios": ["16:9", "9:16"], "resolutions": ["720p", "1080p"],
            "reference_limits": {"images": 1, "videos": 0, "audios": 0}}]

    def test_google_alias_and_1080p_come_from_capabilities(self):
        self.google()
        request = self.submit(self.args("--route", "google", "--model", "omni-preview", "--duration", "8",
            "--ratio", "16:9", "--resolution", "1080p"))
        self.assertEqual(request["model"], "omni-preview")
        self.assertEqual(request["mode"], "text_to_video")

    def test_google_image_ratio_is_left_to_service_without_explicit_choice(self):
        self.google()
        request = self.submit(self.args("--route", "google", "--model", "omni-preview", "--duration", "4",
            "--resolution", "720p", "--image-ref", "vfa1_01900000-0000-7000-8000-000000000001=first_frame"))
        self.assertEqual(request["mode"], "image_to_video")
        self.assertNotIn("aspect_ratio", request)

    def test_declared_counts_and_schema_conflicts_do_not_submit(self):
        self.google()
        for extra in (["--image-ref", "vfa1_01900000-0000-7000-8000-000000000001=identity", "--image-ref", "vfa1_01900000-0000-7000-8000-000000000002=identity"], ["--resolution", "1080p"]):
            self.inventory["schemas"]["video.generate"]["properties"]["resolution"] = {"type": "string", "enum": ["720p"]}
            with self.subTest(extra=extra), patch.object(client, "call_mcp_tool") as calls, self.assertRaises(client.ClientError):
                client.generate_mcp(self.config, self.args("--route", "google", "--model", "omni-preview", "--duration", "4", *extra))
            calls.assert_not_called()

    def test_missing_and_ambiguous_capabilities_do_not_guess(self):
        rows = self.inventory["capabilities"]["routes"]
        rows.append(dict(rows[0]))
        with patch.object(client, "call_mcp_tool") as calls, self.assertRaises(client.ClientError):
            client.generate_mcp(self.config, self.args("--image-ref", "vfa1_01900000-0000-7000-8000-000000000001=identity"))
        calls.assert_not_called()

    def test_preflight_false_never_creates_or_saves_submitting(self):
        with patch.object(client, "call_mcp_tool", return_value={"can_submit": False, "blocked_reason": "quota_exhausted"}) as calls:
            with self.assertRaises(client.MCPToolError) as raised:
                client.generate_mcp(self.config, self.args("--image-ref", "vfa1_01900000-0000-7000-8000-000000000001=identity"))
        self.assertEqual(raised.exception.error["code"], "quota_exhausted")
        self.assertFalse(raised.exception.error["accepted"])
        self.assertEqual(calls.call_count, 1)
        self.assertFalse((self.config.state_dir / "mcp-attempts").exists())

    def test_budget_field_absent_from_schema_stops_before_preflight(self):
        self.inventory["schemas"]["video.generate"]["properties"].pop("budget_limit")
        with patch.object(client, "call_mcp_tool") as calls, self.assertRaisesRegex(client.ClientError, "budget_limit"):
            client.generate_mcp(self.config, self.args("--image-ref", "vfa1_01900000-0000-7000-8000-000000000001=identity", "--budget-limit", "3"))
        calls.assert_not_called()

    def test_higgsfield_credit_ceiling_keeps_its_unit(self):
        self.inventory["capabilities"]["routes"] = [{"route": "higgsfield", "model": "seedance_2_5_draft",
            "configured": True, "enabled": True, "modes": ["reference_to_video"], "resolutions": ["480p"],
            "duration_seconds": {"minimum": 4, "maximum": 15}, "aspect_ratios": ["16:9"]}]
        request = self.submit(self.args("--route", "higgsfield", "--model", "seedance_2_5_draft", "--image-ref", "vfa1_01900000-0000-7000-8000-000000000001=identity", "--price-ceiling", "24"))
        self.assertEqual(request["price_ceiling"], 24)
        self.assertNotIn("budget_limit", request)

    def test_unknown_submission_keeps_original_attempt(self):
        error = client.MCPToolError({"code": "provider_timeout", "message": "provider timeout", "source": "fal", "retryable": True, "accepted": None})
        with patch.object(client, "call_mcp_tool", side_effect=[{"can_submit": True}, error]) as calls:
            args = self.args("--image-ref", "vfa1_01900000-0000-7000-8000-000000000001=identity")
            with self.assertRaises(client.MCPToolError):
                client.generate_mcp(self.config, args)
            with self.assertRaisesRegex(client.ClientError, "unresolved"):
                client.generate_mcp(self.config, args)
        self.assertEqual(calls.call_count, 2)
        record = json.loads(next((self.config.state_dir / "mcp-attempts").glob("*.json")).read_text())
        self.assertEqual(record["state"], "submission_unknown")
        self.assertIsNone(record["error"]["accepted"])

    def test_native_url_and_file_never_transfer(self):
        for field, value in (("--image-ref", "art_legacy=identity"), ("--video-ref", "https://invalid=motion"),
                             ("--audio", "voice.wav")):
            with self.subTest(field=field), patch.object(client, "call_mcp_tool") as calls, self.assertRaises(client.ClientError):
                client.generate_mcp(self.config, self.args(field, value))
            calls.assert_not_called()

    def test_frame_roles_admission_and_recovery(self):
        first = "vfa1_01900000-0000-7000-8000-000000000001"
        last = first[:-1] + "2"
        mode = "first_last_frame_to_video"
        row = dict(route="jimeng", model="seedance_2_6", configured=True, modes=[mode])
        self.inventory["capabilities"]["routes"].append(row)
        def args():
            return self.args("--route", "jimeng", "--model", row["model"],
                             "--image-ref", last + "=last_frame", "--image-ref", first + "=first_frame")
        for quote in ({}, {"can_submit": False}, {"can_submit": True, "budget_approved": False},
                      {"can_submit": True, "reference_mapping": {"images": []}}):
            with self.subTest(quote=quote), patch.object(client, "call_mcp_tool", return_value=quote) as calls:
                with self.assertRaises(client.ClientError):
                    client.generate_mcp(self.config, args())
                self.assertEqual([c.args[1] for c in calls.call_args_list], ["video.preflight"])
        frames = [dict(artifact_id=first, purpose="first_frame"), dict(artifact_id=last, purpose="last_frame")]
        with patch.object(client, "call_mcp_tool", side_effect=[
                dict(can_submit=True, reference_mapping=dict(images=frames)),
                dict(video_task_id="video_task_" + "d" * 32)]) as calls:
            created = client.generate_mcp(self.config, args())
            retry = client.generate_mcp(self.config, args())
            self.assertEqual(created["video_task_id"], retry["video_task_id"])
            self.assertEqual([c.args[1] for c in calls.call_args_list], ["video.preflight", "video.generate"])
            for call in calls.call_args_list:
                self.assertEqual(call.args[2]["mode"], mode)
                self.assertEqual(call.args[2]["references"]["images"], frames)

    def test_effective_schema_rejects_prompt_before_preflight(self):
        row = self.inventory['capabilities']['routes'][0]
        row['parameter_schema'] = {'type': 'object', 'properties': {'prompt': {'type': 'string', 'maxLength': 3}}}
        with patch.object(client, 'call_mcp_tool') as calls, self.assertRaisesRegex(client.ClientError, 'capability.prompt'):
            client.generate_mcp(self.config, self.args('--image-ref', 'vfa1_01900000-0000-7000-8000-000000000001=identity'))
        calls.assert_not_called()

    def test_registry_disallows_selection_before_preflight(self):
        self.inventory['capabilities']['routes'][0]['can_submit'] = False
        with patch.object(client, 'call_mcp_tool') as calls, self.assertRaises(client.ClientError):
            client.generate_mcp(self.config, self.args('--image-ref', 'vfa1_01900000-0000-7000-8000-000000000001=identity'))
        calls.assert_not_called()

    def test_effective_reference_limits_merge_current_mode(self):
        row = self.inventory['capabilities']['routes'][0]
        row['modes'] = ['reference_to_video']
        row['reference_limits'] = {'images': 9, 'videos': 3, 'audios': 3, 'total': 12,
            'minimum_total': 1, 'required_media_any_of': ['images', 'videos'],
            'by_mode': {'reference_to_video': {'images': 2, 'videos': 1, 'audios': 1, 'total': 3}}}
        for extra in ([], ['--audio-ref', 'vfa1_01900000-0000-7000-8000-000000000001=sound'], ['--image-ref', 'vfa1_01900000-0000-7000-8000-000000000001=identity', '--image-ref', 'vfa1_01900000-0000-7000-8000-000000000002=identity', '--image-ref', 'vfa1_01900000-0000-7000-8000-000000000003=identity']):
            with self.subTest(extra=extra), patch.object(client, 'call_mcp_tool') as calls, self.assertRaises(client.ClientError):
                client.generate_mcp(self.config, self.args('--mode', 'reference_to_video', *extra))
            calls.assert_not_called()
        request = self.submit(self.args('--image-ref', 'vfa1_01900000-0000-7000-8000-000000000001=identity', '--image-ref', 'vfa1_01900000-0000-7000-8000-000000000002=costume', '--audio-ref', 'vfa1_01900000-0000-7000-8000-000000000003=sound'))
        self.assertEqual(request['mode'], 'reference_to_video')
        self.assertEqual(len(request['references']['images']), 2)

    def test_mode_default_is_applied_to_text_generation_only(self):
        self.google()
        row = self.inventory['capabilities']['routes'][0]
        row['defaults'] = {'resolution': '720p', 'by_mode': {'text_to_video': {'aspect_ratio': '16:9'}}}
        request = self.submit(self.args('--route', 'google', '--model', 'omni-preview', '--duration', '4'))
        self.assertEqual(request['aspect_ratio'], '16:9')
        self.assertEqual(request['resolution'], '720p')


class ErrorPropagationTests(unittest.TestCase):
    def test_structured_and_text_error_keep_safe_specific_reason(self):
        for structured in (True, False):
            error = {"code": "limits_unavailable", "message": "Credits unavailable https://internal.invalid/a?signature=secret Bearer secret C:\\private\\key.json",
                "source": "higgsfield", "retryable": True, "accepted": False}
            payload = {"error": error}
            result = {"isError": True, "content": [{"type": "text", "text": json.dumps(payload)}]}
            if structured:
                result["structuredContent"] = payload
            with self.subTest(structured=structured), patch.object(client, "_mcp_json_request", return_value=result), self.assertRaises(client.MCPToolError) as raised:
                client.call_mcp_tool(None, "video.create", {})
            diagnostic = raised.exception.error
            self.assertEqual(diagnostic["code"], "limits_unavailable")
            self.assertTrue(diagnostic["retryable"])
            self.assertFalse(diagnostic["accepted"])
            self.assertNotIn("secret", diagnostic["message"])
            self.assertNotIn("internal.invalid", diagnostic["message"])
            self.assertNotIn("private", diagnostic["message"])

    def test_cli_emits_structured_safe_error(self):
        error = client.MCPToolError({"code": "model_retired", "message": "Selected model is retired", "source": "google", "retryable": False, "accepted": False})
        with patch.object(sys, "argv", ["video_client.py", "check"]), patch.object(client, "load_mcp_config"), patch.object(client, "check_mcp_tools", side_effect=error), patch.object(sys, "stderr", new_callable=io.StringIO) as output:
            self.assertEqual(client.main(), 1)
        self.assertEqual(json.loads(output.getvalue())["error"]["code"], "model_retired")

    def test_conflicting_error_envelopes_fail_without_leaking_raw_text(self):
        with patch.object(client, "_mcp_json_request", return_value={"isError": True,
            "structuredContent": {"error": {"code": "authorization_required", "message": "authorization required"}},
            "content": [{"type": "text", "text": json.dumps({"error": {"code": "other"}})}]}), self.assertRaises(client.ProtocolError):
            client.call_mcp_tool(None, "video.create", {})
