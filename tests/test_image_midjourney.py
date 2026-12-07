import argparse
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/verdantflare-image/scripts"))
import image_client


class MidjourneyClientTests(unittest.TestCase):
    def submit(self, engine, model, budget=None):
        args = argparse.Namespace(prompt="square", engine=engine, model=model, aspect_ratio="1:1", resolution=None,
            quality=None, background="auto", project_id="0199c6d3-6d00-7a21-8b4c-123456789abc",
            idempotency_key="test", wait=False, output="", budget_limit=budget, channel_account_id="default")
        with patch.object(image_client, "load_config", return_value=("https://studio.invalid/mcp", "fixture")), patch.object(image_client, "call_mcp_tool", return_value={"task_id": "test", "status": "queued"}) as call:
            self.assertEqual(image_client.cmd_generate(args), 0)
        return call.call_args.args[3]

    def test_explicit_membership_and_gpu_budget(self):
        args = self.submit("midjourney", "midjourney-v8.2", "1.5")
        self.assertEqual(args["engine"], "midjourney")
        self.assertEqual(args["channel_account_id"], "default")
        self.assertEqual((args["budget_limit"], args["budget_unit"]), ("1.5", "gpu_minutes"))
        self.assertNotIn("resolution", args)

    def test_default_models_keep_apimart(self):
        for model in ("midjourney-v8.2", "midjourney-niji-8"):
            self.assertEqual(self.submit(None, model)["engine"], "apimart")

    def test_membership_does_not_invent_currency_budget(self):
        args = self.submit("midjourney", "midjourney-v8.2")
        self.assertNotIn("budget_limit", args)


if __name__ == "__main__":
    unittest.main()
