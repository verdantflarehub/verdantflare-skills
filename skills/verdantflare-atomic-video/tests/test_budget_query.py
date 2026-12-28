import contextlib
import io
import json
from pathlib import Path
from types import SimpleNamespace
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import video_client as client


class BudgetQueryTests(unittest.TestCase):
    def test_muse_free_receipt_requires_exact_basis(self):
        basis = dict(route="muse", model="muse-video-2", aspect_ratio="16:9", duration_seconds=5, mode="image_to_video")
        args = dict(basis, references={"images": [{"purpose": "first_frame", "artifact_id": "fixed"}]})
        basis.update(reference_count=1, count=1)
        receipt = dict(tool="video.create", status="free", items=[], reason=None,
                       points=None, basis=basis, estimated_at="2026-12-28T00:00:00Z")
        self.assertTrue(client.valid_budget_reply(receipt, receipt["tool"]))
        client._check_muse_quote(args, receipt)
        for key in basis:
            for value in (None, "other", True):
                changed = dict(basis)
                if value is None:
                    del changed[key]
                else:
                    changed[key] = value
                with self.subTest(key=key, value=value), self.assertRaises(client.ClientError):
                    client._check_muse_quote(args, dict(receipt, basis=changed))
        for change in (dict(reason="unknown"), dict(points="0"), dict(items=[dict(source="muse")]),
                       dict(status="unknown")):
            with self.assertRaises(client.ClientError):
                client._check_muse_quote(args, dict(receipt, **change))

    def test_muse_quote_is_bound_to_personal_channel(self):
        values = {"model": "Muse Video 2", "prompt": "test"}
        args = client._muse_quote_arguments(values)
        for name in ("Muse", " MUSE-VIDEO-2 ", "muse video 2"):
            self.assertEqual(client._muse_quote_arguments(dict(values, model=name, route="Muse")), args)
        external = dict(model="muse-video-2-ext", route="apimart")
        self.assertEqual(client._muse_quote_arguments(external), external)
        self.assertEqual(args, dict(prompt="test", model="muse-video-2", route="muse"))
        self.assertNotIn("route", values)
        with self.assertRaises(client.ClientError):
            client._muse_quote_arguments(dict(values, route="apimart"))
        with self.assertRaises(client.ClientError):
            client._muse_quote_arguments(dict(values, route="muse", model="other"))
        receipt = dict(basis={"route": "muse"}, items=[dict(source="muse")])
        receipt["basis"]["reference_count"] = 0
        client._check_muse_quote(args, receipt)
        referenced = dict(args, references={"images": [{"purpose": "first_frame"}]})
        with self.assertRaises(client.ClientError):
            client._check_muse_quote(referenced, receipt)
        client._check_muse_quote(referenced, dict(receipt, basis=dict(receipt["basis"], reference_count=1)))
        for change in (dict(duration_seconds=5), dict(aspect_ratio="16:9")):
            with self.assertRaises(client.ClientError):
                client._check_muse_quote(dict(args, **change), receipt)
        for changed in (dict(basis={"route": "other"}), dict(items=[]),
                        dict(items=[dict(source="apimart")]), dict(basis={"route": "muse", "model": "other"})):
            with self.assertRaises(client.ClientError):
                client._check_muse_quote(args, dict(receipt, **changed))
        with self.assertRaisesRegex(client.ClientError, "未提交"):
            client.generate_mcp(None, SimpleNamespace(model="muse-video-2"))

    def test_budget_receipt_agreement(self):
        receipt = {"basis": {"count": 1}, "items": [{"amount": "1.00"}]}
        good = json.dumps(receipt, sort_keys=True)
        for text in (good, good.replace("1.00", "2.00"), good.replace("1}", "true}"),
                     '{"items": [], "items": []}', "private", "null"):
            reply = {"structuredContent": receipt, "content": [
                {"type": "text", "text": good}, {"type": "text", "text": text}]}
            with patch.object(client, "_mcp_json_request", return_value=reply) as rpc:
                invoke = lambda: client.call_mcp_tool(None, "video.budget", {}, via_gateway=True)
                if text == good:
                    self.assertEqual(invoke(), receipt)
                else:
                    with self.assertRaises(client.ProtocolError) as caught:
                        invoke()
                    self.assertNotIn("private", str(caught.exception))
                rpc.assert_called_once()

    def test_mirrored_quote_must_agree(self):
        quote = {"tool": "video.create", "status": "free", "items": [], "points": None,
                 "reason": None, "basis": {"count": 1}, "estimated_at": "2026-12-27T00:00:00Z"}
        reply = {"structuredContent": quote, "isError": False, "_meta": {"trace": "ok"}}
        client._check_budget_content({**reply, **quote, "data": quote})
        for extra in ({"points": "2"}, dict(quote, status="estimated"),
                      {"data": dict(quote, reason="private")}, {"data": None}):
            with self.subTest(extra=extra), self.assertRaises(client.ProtocolError) as caught:
                client._check_budget_content({**reply, **extra})
            self.assertNotIn("private", str(caught.exception))

    def test_cli_only_queries_budget(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
            path = Path(tmp) / "request.json"
            payload = {"project_id": "p", "prompt": "private"}
            path.write_text(json.dumps(payload))
            tool = "video.create"
            stack.enter_context(patch.object(sys, "argv", ["client", "budget", "--tool", tool, "--arguments-file", str(path)]))
            stack.enter_context(patch.object(client, "load_mcp_config"))
            stack.enter_context(patch.object(client, "_discover_mcp_tool", return_value={"name": "video.budget"}))
            quote = dict(tool=tool, status="unknown", estimated_at="2026-12-26T00:00:00Z",
                         basis={"count": 1}, points=None, reason="rate_unknown",
                         items=[dict(source="test", amount=None, unit="USD")])
            call = stack.enter_context(patch.object(client, "call_mcp_tool", return_value=quote))
            output = stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            self.assertEqual(client.main(), 0)
            self.assertEqual(json.loads(output.getvalue()), quote)
            call.assert_called_once()
            self.assertEqual(call.call_args.args[-2:], ("video.budget", {"tool": tool, "arguments": payload}))

            call.reset_mock()
            call.return_value = dict(quote, status="free")
            with self.assertRaisesRegex(client.ClientError, "Invalid video.budget reply"):
                client.cmd_budget(SimpleNamespace(tool=tool, arguments_file=str(path)))
            call.assert_called_once()
            self.assertEqual(call.call_args.args[-2:], ("video.budget", {"tool": tool, "arguments": payload}))
            self.assertEqual(json.loads(output.getvalue()), quote)

            for key in ("prompt", "negative_prompt", "account_id", "channel_account_id", "api_key",
                        "password", "token", "access_token", "refresh_token", "authorization", "platform_points",
                        "Authorization", "API_KEY", "Prompt", "Platform_Points",
                        "channelAccountId", "apiKey", "access-token", "negativePrompt", "platformPoints", "refreshToken", "Account-ID"):
                with self.subTest(key=key):
                    call.reset_mock()
                    call.return_value = dict(quote, basis={"count": 1, "workflow": {"specifications": [[{key: "private"}]]}})
                    with self.assertRaisesRegex(client.ClientError, "Invalid video.budget reply"):
                        client.cmd_budget(SimpleNamespace(tool=tool, arguments_file=str(path)))
                    call.assert_called_once()
                    self.assertEqual(json.loads(output.getvalue()), quote)
            public = {"count": 1, "workflow": {"specifications": [{"steps": 12, "batch_size": 2, "input_tokens": 32, "token_count": 4, "reference_count": 1}]}}
            self.assertTrue(client.valid_budget_reply(dict(quote, basis=public), tool))

    def test_budget_receipt_consistency(self):
        tool = "video.create"
        usd = dict(source="a", amount="0.010", unit="USD")
        zero = dict(source="b", amount="0", unit="credits")
        missing = dict(source="c", amount=None, unit="credits")
        quote = dict(tool=tool, estimated_at="2026-12-26T00:00:00.123456789Z",
                     basis={"count": 1}, status="estimated", items=[usd, zero], points=None, reason=None)
        remainder = dict(zero, amount=None)
        for changes in (dict(status="partial", items=[zero, remainder], reason="no_rate"),
                        dict(status="partial", items=[remainder, zero], reason="no_rate"),
                        dict(items=[zero, dict(zero, source="c")]),
                        dict(items=[zero, dict(zero, unit="USD")]),
                        {}, dict(points="1.5"), dict(status="free", items=[]),
                        dict(status="partial", items=[zero, missing], reason="no_rate"),
                        dict(status="unknown", items=[missing], reason="no_rate")):
            with self.subTest(changes=changes):
                self.assertTrue(client.valid_budget_reply({**quote, **changes}, tool))
        for changes in (dict(items=[zero, dict(zero, amount="1")]),
                        dict(status="unknown", items=[missing, missing], reason="no_rate"),
                        dict(status="partial", items=[zero, zero, remainder], reason="no_rate"),
                        dict(tool="other.create"), dict(platform_points="1"), dict(points=1),
                        dict(points="-1"), dict(status="free"),
                        dict(status="free", items=[], points="0"),
                        dict(status="free", items=[], points="2"),
                        dict(status="free", items=[], reason="rate_unknown"), dict(status="partial", reason="no_rate"),
                        dict(status="partial", items=[zero, missing]), dict(status="unknown", items=[missing]),
                        dict(status="unknown", reason="no_rate"), dict(items=[]), dict(items=[missing]),
                        dict(items=[dict(usd, amount=1.1)]), dict(items=[dict(usd, unit=None)]),
                        dict(items=[dict(usd, amount="1e2")]), dict(items=[dict(usd, source=" ")]),
                        dict(items=[dict(usd, budget_limit="5")]), dict(basis={"count": True}),
                        dict(basis={"count": 1, "prompt": "private"}), dict(reason=" "),
                        dict(estimated_at="2026-02-30T00:00:00Z")):
            with self.subTest(changes=changes):
                self.assertFalse(client.valid_budget_reply({**quote, **changes}, tool))

    def test_nested_workflow_data_is_not_an_execution_control(self):
        client.reject_controls({"workflow_params": {"curve": {"points": [1, 2]}},
                                "metadata": {"approval": True}})

    def test_reject_even_null_control(self):
        for key in ("budget_limit", "budget_unit", "price_ceiling", "total_budget", "budget_per_call", "points",
                    "platform_points", "budget", "quote_id", "approval",
                    "approved", "approval_id", "budget_approved"):
            with self.assertRaisesRegex(client.ClientError, "unsupported_parameter"):
                client.reject_controls({key: None})
            for tool, args in [
                ("video.create", {key: None}),
                ("video.budget", {"tool": "video.create", "arguments": {key: None}}),
                ("video.create", {"workflow_params": {key: "retired"}}),
                ("video.budget", {"tool": "video.create", "arguments": {"workflow_params": {key: None}}}),
            ]:
                with self.assertRaisesRegex(client.ClientError, "unsupported_parameter: " + key):
                    client.call_mcp_tool(None, tool, args)
