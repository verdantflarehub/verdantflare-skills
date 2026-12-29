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
import image_client as client


class BudgetQueryTests(unittest.TestCase):
    def test_budget_failure_only_displays_consistent_known_codes(self):
        data = {"error": {"code": "dependency_unavailable", "message": "private"}}
        reply = {"isError": True, "structuredContent": data,
                 "content": [{"type": "text", "text": json.dumps(data)}]}
        for error, known in [
                (reply, True), ({"isError": True, "content": reply["content"]}, True),
                (dict(reply, structuredContent={"code": "invalid_argument"}), False),
                (dict(reply, content=[{"type": "text", "text": '{"code":"private","code":"forbidden"}'}]), False),
                (dict(reply, status="free"), False),
                ({"isError": True, "structuredContent": {"code": "private"}}, False)]:
            with self.subTest(known=known), patch.object(client.Studio, "rpc", return_value=error):
                reader = object.__new__(client.ImageStudio)
                with self.assertRaises(client.BudgetQueryError) as caught:
                    reader.rpc("tools/call", {"name": "image.budget"})
                text = str(caught.exception)
                self.assertEqual("dependency_unavailable" in text, known)
                self.assertIn("未提交", text)
                for forbidden in ("private", "原任务", "invalid_argument", "forbidden"):
                    self.assertNotIn(forbidden, text)
                self.assertIs(reader.rpc("tools/call", {"name": "image.create"}), error)

    def test_quote_transport_error_does_not_suggest_recovering_a_job(self):
        for failure in (client.TransferError("private"), TimeoutError("private")):
            with patch.object(client, "ImageStudio", side_effect=failure) as studio:
                with self.assertRaises(client.BudgetQueryError) as caught:
                    client.call_mcp_tool("https://example.invalid/mcp", "token", "image.budget", {})
                self.assertNotIn("private", str(caught.exception))
                self.assertNotIn("原任务", str(caught.exception))
                studio.assert_called_once()

    def test_related_operations_use_only_image_budget(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(client, "load_config", return_value=("https://example.invalid/mcp", "token")), patch.object(client, "call_mcp_tool") as call:
            path = Path(directory) / "args.json"
            def run(tool, values):
                path.write_text(json.dumps(values), encoding="utf-8")
                with contextlib.redirect_stdout(io.StringIO()) as output:
                    client.cmd_budget(SimpleNamespace(tool=tool, arguments_file=path))
                return json.loads(output.getvalue())

            self.assertEqual(len(client.RELATED_BUDGET_TARGETS), 10)
            for tool in client.RELATED_BUDGET_TARGETS:
                call.reset_mock()
                values = {"project_id": "p"}
                basis = {"count": 1}
                if tool == "tryon.retry":
                    values = {"task_id": "t", "index": 0}
                    basis.update(face_count=0, engine="gemini")
                if tool == "tryon.create":
                    values.update(count=2, face_lock=True)
                    basis.update(count=2, face_count=2, engine="gemini")
                receipt = dict(tool=tool, status="unknown", basis=basis, estimated_at="2026-12-29T00:00:00Z",
                               reason="rate_unknown", points=None, items=[dict(source="google", unit="USD", amount=None)])
                call.return_value = receipt
                self.assertEqual(run(tool, values), receipt)
                call.assert_called_once()
                self.assertEqual(call.call_args.args[-2:], ("image.budget", {"tool": tool, "arguments": values}))
                if tool.startswith("tryon."):
                    for change in (dict(count=3), dict(face_count=True)):
                        call.return_value = dict(receipt, basis=dict(basis, **change))
                        with self.assertRaises(client.ImageClientError):
                            run(tool, values)

            call.reset_mock()
            for tool, values in (("tryon.create", {"idempotency_key": "t"}), ("tryon.retry", {"index": 0}),
                                 ("photocraft.color_grade", {"budget_limit": 1}), ("photocraft.budget", {}),
                                 ("tryon.list", {}), ("video.create", {}), ("image.budget", {})):
                with self.assertRaises(client.ImageClientError):
                    run(tool, values)
            call.assert_not_called()

    def test_muse_free_set_requires_actual_prompt_count(self):
        args = dict(engine="muse", model="muse-image-2", prompts=["a", "b"])
        receipt = dict(tool="image.create_set", status="free", items=[], reason=None,
                       points=None, basis=dict(engine="muse", model="muse-image-2", count=1, reference_count=0))
        with self.assertRaises(client.ImageClientError):
            client._check_muse_quote(args, receipt)
        client._check_muse_quote(args, dict(receipt, basis=dict(receipt["basis"], count=2)))

    def test_muse_free_receipt_requires_exact_basis(self):
        basis = dict(engine="muse", model="muse-image-2", aspect_ratio="16:9", resolution="2k")
        args = dict(basis, reference_artifact_ids=["fixed"])
        basis.update(reference_count=1, count=1)
        receipt = dict(tool="image.create", status="free", items=[], reason=None,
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
                with self.subTest(key=key, value=value), self.assertRaises(client.ImageClientError):
                    client._check_muse_quote(args, dict(receipt, basis=changed))
        for change in (dict(reason="unknown"), dict(points="0"), dict(items=[dict(source="muse")]),
                       dict(status="unknown")):
            with self.assertRaises(client.ImageClientError):
                client._check_muse_quote(args, dict(receipt, **change))

    def test_muse_quote_is_bound_to_personal_channel(self):
        values = {"model": "Muse Image 2", "prompt": "test"}
        args = client._muse_quote_arguments(values)
        for name in ("Muse", " MUSE-IMAGE-2 ", "muse image 2"):
            self.assertEqual(client._muse_quote_arguments(dict(values, model=name, engine="Muse")), args)
        external = dict(model="muse-image-2-ext", engine="apimart")
        self.assertEqual(client._muse_quote_arguments(external), external)
        self.assertEqual(args, dict(prompt="test", model="muse-image-2", engine="muse"))
        self.assertNotIn("engine", values)
        with self.assertRaises(client.ImageClientError):
            client._muse_quote_arguments(dict(values, engine="apimart"))
        with self.assertRaises(client.ImageClientError):
            client._muse_quote_arguments(dict(values, engine="muse", model="other"))
        receipt = dict(basis={"engine": "muse"}, items=[dict(source="muse")])
        receipt["basis"]["reference_count"] = 0
        client._check_muse_quote(args, receipt)
        referenced = dict(args, reference_artifact_ids=["fixed"])
        with self.assertRaises(client.ImageClientError):
            client._check_muse_quote(referenced, receipt)
        client._check_muse_quote(referenced, dict(receipt, basis=dict(receipt["basis"], reference_count=1)))
        for changed in (dict(basis={"engine": "other"}), dict(items=[]),
                        dict(items=[dict(source="apimart")]), dict(basis={"engine": "muse", "model": "other"})):
            with self.assertRaises(client.ImageClientError):
                client._check_muse_quote(args, dict(receipt, **changed))
        with self.assertRaisesRegex(client.ImageClientError, "未提交"):
            client.cmd_generate(SimpleNamespace(model="muse-image-2"))

    def test_budget_receipt_agreement(self):
        receipt = {"basis": {"count": 1}, "items": [{"amount": "1.00"}]}
        good = json.dumps(receipt, sort_keys=True)
        for text in (good, good.replace("1.00", "2.00"), good.replace("1}", "true}"),
                     '{"items": [], "items": []}', "private", "null"):
            reply = {"structuredContent": receipt, "content": [
                {"type": "text", "text": good}, {"type": "text", "text": text}]}
            with patch.object(client.Studio, "rpc", return_value=reply) as rpc:
                studio = object.__new__(client.ImageStudio)
                invoke = lambda: studio._tool("studio.invoke_tool", {"name": "image.budget", "arguments": {}})
                if text == good:
                    self.assertEqual(invoke(), receipt)
                else:
                    with self.assertRaises(client.ImageClientError) as caught:
                        invoke()
                    self.assertNotIn("private", str(caught.exception))
                rpc.assert_called_once()

    def test_quote_route_in_image_inventory(self):
        self.assertIn("image.budget", client.ImageStudio.tools)
        self.assertNotIn("image.budget", client.Studio.tools)

    def test_mirrored_quote_must_agree(self):
        quote = {"tool": "image.create", "status": "free", "items": [], "points": None,
                 "reason": None, "basis": {"count": 1}, "estimated_at": "2026-12-27T00:00:00Z"}
        reply = {"structuredContent": quote, "isError": False, "_meta": {"trace": "ok"}}
        client._check_budget_content({**reply, **quote, "data": quote})
        for extra in ({"points": "2"}, dict(quote, status="estimated"),
                      {"data": dict(quote, reason="private")}, {"data": None}):
            with self.subTest(extra=extra), self.assertRaises(client.ImageClientError) as caught:
                client._check_budget_content({**reply, **extra})
            self.assertNotIn("private", str(caught.exception))

    def test_cli_only_queries_budget(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
            path = Path(tmp) / "request.json"
            payload = {"project_id": "p", "prompt": "private"}
            path.write_text(json.dumps(payload))
            tool = "image.create"
            stack.enter_context(patch.object(sys, "argv", ["client", "budget", "--tool", tool, "--arguments-file", str(path)]))
            stack.enter_context(patch.object(client, "load_config", return_value=("/mcp", "")))
            stack.enter_context(patch.object(client, "is_mcp_endpoint", return_value=True))
            quote = dict(tool=tool, status="unknown", estimated_at="2026-12-26T00:00:00Z",
                         basis={"count": 1}, points=None, reason="rate_unknown",
                         items=[dict(source="test", amount=None, unit="USD")])
            call = stack.enter_context(patch.object(client, "call_mcp_tool", return_value=quote))
            output = stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            self.assertEqual(client.main(), 0)
            self.assertEqual(json.loads(output.getvalue()), quote)
            call.assert_called_once()
            self.assertEqual(call.call_args.args[-2:], ("image.budget", {"tool": tool, "arguments": payload}))

            call.reset_mock()
            call.return_value = dict(quote, status="free")
            with self.assertRaisesRegex(client.ImageClientError, "Invalid image.budget reply"):
                client.cmd_budget(SimpleNamespace(tool=tool, arguments_file=str(path)))
            call.assert_called_once()
            self.assertEqual(call.call_args.args[-2:], ("image.budget", {"tool": tool, "arguments": payload}))
            self.assertEqual(json.loads(output.getvalue()), quote)

            for key in ("prompt", "negative_prompt", "account_id", "channel_account_id", "api_key",
                        "password", "token", "access_token", "refresh_token", "authorization", "platform_points",
                        "Authorization", "API_KEY", "Prompt", "Platform_Points",
                        "channelAccountId", "apiKey", "access-token", "negativePrompt", "platformPoints", "refreshToken", "Account-ID"):
                with self.subTest(key=key):
                    call.reset_mock()
                    call.return_value = dict(quote, basis={"count": 1, "workflow": {"specifications": [[{key: "private"}]]}})
                    with self.assertRaisesRegex(client.ImageClientError, "Invalid image.budget reply"):
                        client.cmd_budget(SimpleNamespace(tool=tool, arguments_file=str(path)))
                    call.assert_called_once()
                    self.assertEqual(json.loads(output.getvalue()), quote)
            public = {"count": 1, "workflow": {"specifications": [{"steps": 12, "batch_size": 2, "input_tokens": 32, "token_count": 4, "reference_count": 1}]}}
            self.assertTrue(client.valid_budget_reply(dict(quote, basis=public), tool))

    def test_budget_receipt_consistency(self):
        tool = "image.create"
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
            with self.assertRaisesRegex(client.ImageClientError, "unsupported_parameter"):
                client.reject_controls({key: None})
            for tool, args in [
                ("image.create", {key: None}),
                ("image.budget", {"tool": "image.create", "arguments": {key: None}}),
                ("image.create", {"workflow_params": {key: "retired"}}),
                ("image.budget", {"tool": "image.create", "arguments": {"workflow_params": {key: None}}}),
            ]:
                with self.assertRaisesRegex(client.ImageClientError, "unsupported_parameter: " + key):
                    client.call_mcp_tool(None, None, tool, args)
