"""Tests for Studio lite tool discovery and gateway invocation in video_client."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
TESTS = Path(__file__).resolve().parent
if str(TESTS) not in sys.path:
    sys.path.insert(0, str(TESTS))

import mcp_fixture
import video_client as client


def _mcp_result(payload: dict, *, is_error: bool = False) -> dict:
    return {"structuredContent": payload, "isError": is_error}


def _jimeng_capabilities(*, configured: bool = True, enabled: bool = True, can_submit: bool = True) -> dict:
    return {
        "default_route": "h3-fasth3",
        "default_model": "minimax-h3-ref2va",
        "routes": [
            {
                "route": "jimeng",
                "model": "seedance_2_6",
                "configured": configured,
                "enabled": enabled,
                "can_submit": can_submit,
                "readiness": "not_checked",
                "duration_seconds": {"minimum": 4, "maximum": 30},
                "resolutions": ["720p", "1080p", "4k"],
                "aspect_ratios": ["16:9", "9:16", "4:3", "3:4", "1:1", "21:9"],
                "modes": ["text_to_video", "image_to_video", "first_last_frame_to_video", "reference_to_video"],
                "defaults": {"resolution": "1080p", "aspect_ratio": "16:9"},
                "reference_limits": {"images": 30, "videos": 10, "audios": 10, "total": 50, "minimum_total": 0},
            }
        ],
    }


def _s03_args(**overrides) -> argparse.Namespace:
    base = dict(
        image=[],
        image_url=[],
        video=[],
        video_url=[],
        audio=[],
        audio_url=[],
        output=None,
        watermark=False,
        generate_audio=True,
        project_id="01900000-0000-7000-8000-000000000001",
        idempotency_key="tlbb-s03-dy-03-jimeng-sd26-720-r1",
        prompt="S03 dantian finger shot",
        route="jimeng",
        model="seedance_2_6",
        mode="image_to_video",
        resolution="720p",
        duration=4,
        ratio="16:9",
        image_ref=["vfa1_01900000-0000-7000-8000-000000000002=first_frame"],
        video_ref=[],
        audio_ref=[],
        upscale=None,
        budget_limit=None,
        channel_account_id=None,
        price_ceiling=None,
        quality_profile=None,
        regenerate_2k=False,
        grid_mode=None,
        interpolate=False,
        title="S03-DY-03",
        grok_terms=None,
    )
    base.update(overrides)
    return argparse.Namespace(**base)


class ToolDiscoveryTests(unittest.TestCase):
    def _config(self, tmp: str) -> client.MCPConfig:
        return client.MCPConfig(url="https://studio.example.test/mcp", token="tok-" + "a" * 32, state_dir=Path(tmp))

    def test_full_and_lite_inventories_match_authorized_tools_and_schemas(self):
        all_schemas = mcp_fixture.schemas()
        caps = _jimeng_capabilities()
        catalog = {
            "video.status": {"type": "object", "properties": {"video_task_id": {"type": "string"}}},
            "video.result": {"type": "object", "properties": {"video_task_id": {"type": "string"}}},
            "video.create": all_schemas["video.create"],
            "video.preflight": all_schemas["video.preflight"],
            "video.capabilities": {"type": "object", "properties": {}},
        }

        def full_rpc(_cfg, method, params):
            if method == "tools/list":
                if not params:
                    return {
                        "tools": [
                            {"name": "video.status", "inputSchema": catalog["video.status"]},
                            {"name": "video.result", "inputSchema": catalog["video.result"]},
                        ],
                        "nextCursor": "p2",
                    }
                self.assertEqual(params, {"cursor": "p2"})
                return {
                    "tools": [
                        {"name": "video.create", "inputSchema": catalog["video.create"]},
                        {"name": "video.preflight", "inputSchema": catalog["video.preflight"]},
                        {"name": "video.capabilities", "inputSchema": catalog["video.capabilities"]},
                    ]
                }
            if method == "tools/call" and params["name"] == "video.capabilities":
                return _mcp_result(caps)
            raise AssertionError(f"unexpected full RPC: {method} {params}")

        def lite_rpc(_cfg, method, params):
            if method == "tools/list":
                return {
                    "tools": [
                        {"name": "video.status", "inputSchema": catalog["video.status"]},
                        {"name": "studio.discover_tools", "inputSchema": {"type": "object", "properties": {}}},
                        {"name": "studio.invoke_tool", "inputSchema": {"type": "object", "properties": {}}},
                    ]
                }
            if method == "tools/call" and params["name"] == "studio.discover_tools":
                args = params["arguments"]
                self.assertTrue(args.get("include_schema"))
                name = args["name"]
                if name in catalog:
                    return _mcp_result({"tools": [{"name": name, "inputSchema": catalog[name]}]})
                return _mcp_result({"tools": []})
            if method == "tools/call" and params["name"] == "studio.invoke_tool":
                inner = params["arguments"]
                if inner["name"] == "video.capabilities":
                    return _mcp_result(caps)
            raise AssertionError(f"unexpected lite RPC: {method} {params}")

        with tempfile.TemporaryDirectory() as tmp:
            cfg = self._config(tmp)
            with mock.patch.object(client, "_mcp_json_request", side_effect=full_rpc):
                full_inv = client.check_mcp_tools(cfg)
            with mock.patch.object(client, "_mcp_json_request", side_effect=lite_rpc):
                lite_inv = client.check_mcp_tools(cfg)

        self.assertEqual(full_inv["create_tool"], "video.create")
        self.assertEqual(lite_inv["create_tool"], "video.create")
        self.assertEqual(full_inv["create_supports_title"], True)
        self.assertEqual(lite_inv["create_supports_title"], True)
        for name in ("video.create", "video.result", "video.preflight", "video.capabilities", "video.status"):
            self.assertIn(name, lite_inv["tools"])
            self.assertEqual(lite_inv["schemas"][name], full_inv["schemas"][name])
        self.assertEqual(lite_inv["discovery_mode"], "lite")
        self.assertTrue(lite_inv["invoke_via_gateway"])
        self.assertIn("video.create", lite_inv["discovered_tools"])
        self.assertIn("video.result", lite_inv["discovered_tools"])

    def test_distinguishes_missing_tool_access_denied_and_disabled_channel(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = self._config(tmp)

            # 1. Truly missing tools even after studio.discover_tools
            def missing_rpc(_cfg, method, params):
                if method == "tools/list":
                    return {
                        "tools": [
                            {"name": "video.status", "inputSchema": {"type": "object", "properties": {}}},
                            {"name": "studio.discover_tools", "inputSchema": {"type": "object", "properties": {}}},
                        ]
                    }
                if method == "tools/call" and params["name"] == "studio.discover_tools":
                    return _mcp_result({"tools": []})
                raise AssertionError(f"unexpected RPC: {method} {params}")

            with mock.patch.object(client, "_mcp_json_request", side_effect=missing_rpc):
                with self.assertRaisesRegex(client.ClientError, r"missing required tools: video\.result, video\.create"):
                    client.check_mcp_tools(cfg)

            # 2. Access denied during discovery must surface as MCPToolError, not fake missing or ok
            def denied_rpc(_cfg, method, params):
                if method == "tools/list":
                    return {
                        "tools": [
                            {"name": "video.status", "inputSchema": {"type": "object", "properties": {}}},
                            {"name": "studio.discover_tools", "inputSchema": {"type": "object", "properties": {}}},
                        ]
                    }
                if method == "tools/call" and params["name"] == "studio.discover_tools":
                    return _mcp_result({"error": {"code": "forbidden", "message": "tool access denied"}}, is_error=True)
                raise AssertionError(f"unexpected RPC: {method} {params}")

            with mock.patch.object(client, "_mcp_json_request", side_effect=denied_rpc):
                with self.assertRaises(client.MCPToolError) as ctx:
                    client.check_mcp_tools(cfg)
                self.assertEqual(ctx.exception.error["code"], "forbidden")

            # 3. Tools discoverable, but channel route is disabled/not configured -> select_route rejects
            all_schemas = mcp_fixture.schemas()
            disabled_caps = _jimeng_capabilities(configured=False, enabled=False, can_submit=False)

            def disabled_rpc(_cfg, method, params):
                if method == "tools/list":
                    return {
                        "tools": [
                            {"name": "video.status", "inputSchema": {"type": "object", "properties": {}}},
                            {"name": "studio.discover_tools", "inputSchema": {"type": "object", "properties": {}}},
                            {"name": "studio.invoke_tool", "inputSchema": {"type": "object", "properties": {}}},
                        ]
                    }
                if method == "tools/call" and params["name"] == "studio.discover_tools":
                    name = params["arguments"]["name"]
                    if name in ("video.create", "video.preflight"):
                        return _mcp_result({"tools": [{"name": name, "inputSchema": all_schemas[name]}]})
                    if name in ("video.result", "video.capabilities"):
                        return _mcp_result({"tools": [{"name": name, "inputSchema": {"type": "object", "properties": {}}}]})
                    return _mcp_result({"tools": []})
                if method == "tools/call" and params["name"] == "studio.invoke_tool":
                    if params["arguments"]["name"] == "video.capabilities":
                        return _mcp_result(disabled_caps)
                raise AssertionError(f"unexpected RPC: {method} {params}")

            with mock.patch.object(client, "_mcp_json_request", side_effect=disabled_rpc):
                with self.assertRaisesRegex(client.ClientError, "not configured or enabled"):
                    client.generate_mcp(cfg, _s03_args())

    def test_s03_generate_and_idempotent_recovery_under_lite_catalog(self):
        all_schemas = mcp_fixture.schemas()
        caps = _jimeng_capabilities()
        invoked: list[tuple[str, dict]] = []

        def lite_rpc(_cfg, method, params):
            if method == "tools/list":
                return {
                    "tools": [
                        {"name": "video.status", "inputSchema": {"type": "object", "properties": {}}},
                        {"name": "studio.discover_tools", "inputSchema": {"type": "object", "properties": {}}},
                        {"name": "studio.invoke_tool", "inputSchema": {"type": "object", "properties": {}}},
                    ]
                }
            if method == "tools/call" and params["name"] == "studio.discover_tools":
                name = params["arguments"]["name"]
                if name in ("video.create", "video.preflight"):
                    return _mcp_result({"tools": [{"name": name, "inputSchema": all_schemas[name]}]})
                if name in ("video.result", "video.capabilities"):
                    return _mcp_result({"tools": [{"name": name, "inputSchema": {"type": "object", "properties": {}}}]})
                return _mcp_result({"tools": []})
            if method == "tools/call" and params["name"] == "studio.invoke_tool":
                inner_name = params["arguments"]["name"]
                inner_args = params["arguments"]["arguments"]
                invoked.append((inner_name, inner_args))
                if inner_name == "video.capabilities":
                    return _mcp_result(caps)
                if inner_name == "video.preflight":
                    return _mcp_result({"status": "validated", "can_submit": True, "route": "jimeng"})
                if inner_name == "video.create":
                    return _mcp_result(
                        {
                            "video_task_id": "video_task_0123456789abcdef0123456789abcdef",
                            "status": "queued",
                        }
                    )
            raise AssertionError(f"unexpected RPC: {method} {params}")

        with tempfile.TemporaryDirectory() as tmp:
            cfg = self._config(tmp)
            with mock.patch.object(client, "_mcp_json_request", side_effect=lite_rpc):
                first = client.generate_mcp(cfg, _s03_args())
                # Second call with same idempotency key recovers from local attempt without re-submitting
                second = client.generate_mcp(cfg, _s03_args())

        self.assertEqual(first["video_task_id"], "video_task_0123456789abcdef0123456789abcdef")
        self.assertEqual(second["video_task_id"], first["video_task_id"])
        call_names = [name for name, _ in invoked]
        # Second call only calls video.capabilities (from check_mcp_tools), not preflight/create again
        self.assertEqual(call_names, ["video.capabilities", "video.preflight", "video.create", "video.capabilities"])
        preflight_args = invoked[1][1]
        self.assertEqual(preflight_args["route"], "jimeng")
        self.assertEqual(preflight_args["model"], "seedance_2_6")
        self.assertEqual(preflight_args["mode"], "image_to_video")
        self.assertEqual(preflight_args["resolution"], "720p")
        self.assertEqual(preflight_args["duration_seconds"], 4)
        self.assertEqual(preflight_args["aspect_ratio"], "16:9")


if __name__ == "__main__":
    unittest.main()
