import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import image_client as client


class BudgetQueryTests(unittest.TestCase):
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

    def test_reject_even_null_control(self):
        for key in ("budget_limit", "budget_unit", "price_ceiling", "points"):
            with self.assertRaisesRegex(client.ImageClientError, "unsupported_parameter"):
                client.reject_controls({key: None})
