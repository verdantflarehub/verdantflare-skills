import hashlib
import copy
import io
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import wave

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/verdantflare-atomic-speech/scripts"
sys.path.insert(0, str(SCRIPTS))
from prepare_voice_profile import inspect_reference, prepare, read_json
from morph_voice_reference import verify_pair


def wav(seconds=1, channels=1, width=2, sample=2000, rate=16000):
    stream = io.BytesIO()
    with wave.open(stream, "wb") as output:
        output.setparams((channels, width, rate, 0, "NONE", "NONE"))
        # Alternating finite samples; no real recording or synthesis dependency.
        output.writeframes((sample.to_bytes(width, "little", signed=True) + (-sample).to_bytes(width, "little", signed=True)) * (round(seconds * rate) * channels // 2))
    return stream.getvalue()


def capabilities():
    return {"engine": "indextts2", "configured_model_manifest_sha256": "a" * 64, "ready": True,
            "reference_seconds": {"min": 1, "max": 15}, "reference_max_bytes": 2 << 20}


def ref():
    return dict(zip(("store_id", "artifact_id", "version_id"),
                    [f"00000000-0000-7000-8000-{i:012d}" for i in range(1, 4)]))


def sidecar(data):
    return dict(artifact_id="vfa1_" + ref()["version_id"], size=len(data), sha256=hashlib.sha256(data).hexdigest())


def prepare_scoped(data, caps, voice, label):
    return prepare(data, sidecar(data), caps, voice, label,
                   project_id=ref()["store_id"], revision_id=ref()["artifact_id"])


def current_capabilities():
    return {"service_version": "0.2.0", "engines": [{"engine": "indextts2", "ready": True,
            "model_manifest_sha256": "a" * 64,
            "reference_audio": {"min_seconds": 3, "max_seconds": 15, "max_bytes": 10485760,
                                "sample_rates_hz": [16000, 24000], "channels": 1}}]}


def generation(data, text="同一句话。"):
    return {"request": {"text": text, "language": "zh-CN"},
            "runtime_outputs": [{"name": "original.wav", "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}]}


class ReferenceTests(unittest.TestCase):
    def test_pending_binding_and_stale_audio(self):
        data = wav()
        legacy = ref()
        receipt = {"artifact_id": "vfa1_" + legacy["version_id"], "sha256": hashlib.sha256(data).hexdigest(),
                   "size": len(data)}
        scope = dict(project_id=legacy["store_id"], revision_id=legacy["artifact_id"])
        with self.assertRaises(ValueError):
            prepare(data, legacy, capabilities(), "voice-b", "Test", **scope)
        draft, intake = prepare(data, receipt, capabilities(), "voice-b", "Test", **scope)
        self.assertEqual(draft.pop("pending_voice_binding"), scope)
        self.assertEqual(intake["registration"], "pending_studio_binding")
        self.assertFalse(intake["remote_membership_verified"])
        self.assertEqual(draft["reference"].pop("artifact_id"), "vfa1_" + legacy["version_id"])
        self.assertNotIn("content_ref", draft["reference"])
        for invalid in (dict(receipt, size=1), dict(receipt, sha256="0"*64), dict(receipt, artifact_id="native")):
            with self.assertRaises(ValueError):
                prepare(data, invalid, capabilities(), "voice-b", "Test", **scope)
        with self.assertRaises(ValueError):
            prepare(wav(sample=2222), receipt, capabilities(), "voice-b", "Test", **scope)

    def test_offline_sidecar_cli(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            data = wav(seconds=3)
            (root / "reference.wav").write_bytes(data)
            (root / "caps.json").write_text(json.dumps(current_capabilities()))
            command = [sys.executable, str(SCRIPTS / "prepare_voice_profile.py"), "--reference", str(root / "reference.wav"),
                       "--project-id", ref()["store_id"], "--revision-id", ref()["artifact_id"],
                       "--capabilities", str(root / "caps.json"), "--voice-id", "test", "--label", "Test",
                       "--out", str(root / "out")]
            self.assertNotEqual(subprocess.run(command, capture_output=True).returncode, 0)
            self.assertFalse((root / "out").exists())
            receipt = {"artifact_id": "vfa1_" + ref()["version_id"], "size": len(data),
                       "sha256": hashlib.sha256(data).hexdigest()}
            (root / "reference.wav.json").write_text(json.dumps(receipt))
            result = subprocess.run(command, capture_output=True, check=True)
            self.assertEqual(json.loads(result.stdout)["registration"], "pending_studio_binding")
            profile = json.loads((root / "out/profile.json").read_bytes())
            self.assertEqual(profile["reference"]["artifact_id"], receipt["artifact_id"])
            self.assertEqual(profile["listening_review"], "pending")

    def test_current_engines_result_uses_selected_model_limits_and_version(self):
        caps = current_capabilities()
        original = copy.deepcopy(caps)
        profile, intake = prepare_scoped(wav(seconds=3), caps, "voice-b", "Test")
        self.assertEqual(profile["model_manifest_sha256"], "a" * 64)
        self.assertEqual(intake["service_version"], "0.2.0")
        self.assertTrue(intake["ready_at_discovery"])
        self.assertFalse(intake["remote_membership_verified"])
        self.assertEqual(caps, original)
        caps["engines"][0]["ready"] = False
        self.assertFalse(prepare_scoped(wav(seconds=3), caps, "voice-b", "Test")[1]["ready_at_discovery"])

    def test_current_limits_reject_short_duration_rate_and_size(self):
        caps = current_capabilities()
        for data in (wav(), wav(seconds=3, rate=22050)):
            with self.assertRaisesRegex(ValueError, "current capability limits"):
                prepare_scoped(data, caps, "test", "Test")
        caps["engines"][0]["reference_audio"]["max_bytes"] = 100
        with self.assertRaisesRegex(ValueError, "current capability limits"):
            prepare_scoped(wav(seconds=3), caps, "test", "Test")

    def test_current_ambiguous_missing_and_malformed_engines_rejected(self):
        engine = current_capabilities()["engines"][0]
        cases = [{"engines": []}, {"engines": [engine, engine]}, {"engines": {}},
                 {"engines": [None]}, {"engines": [{"engine": "unknown"}]},
                 dict(current_capabilities(), engine="indextts2"),
                 dict(current_capabilities(), reference_seconds={"min": 1, "max": 15})]
        for key, value in (("reference_audio", None), ("model_manifest_sha256", "0" * 64), ("ready", "true")):
            candidate = current_capabilities();candidate["engines"][0][key] = value;cases.append(candidate)
        for key, value in (("sample_rates_hz", [True]), ("sample_rates_hz", [16000, 16000]),
                           ("channels", True), ("min_seconds", float("nan"))):
            candidate = current_capabilities();candidate["engines"][0]["reference_audio"][key] = value;cases.append(candidate)
        for caps in cases:
            with self.subTest(caps=caps), self.assertRaises(ValueError):
                prepare_scoped(wav(seconds=3), caps, "test", "Test")

    def test_cli_accepts_current_result_without_inference(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "reference.wav").write_bytes(wav(seconds=3))
            (root / "reference.wav.json").write_text(json.dumps(sidecar((root / "reference.wav").read_bytes())))
            (root / "caps.json").write_text(json.dumps(current_capabilities()))
            command = [sys.executable, str(SCRIPTS / "prepare_voice_profile.py"), "--reference", str(root / "reference.wav"), "--project-id", ref()["store_id"], "--revision-id", ref()["artifact_id"], "--capabilities", str(root / "caps.json"), "--voice-id", "test", "--label", "Test", "--out", str(root / "out")]
            result = subprocess.run(command, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertEqual(json.loads((root / "out/profile.json").read_text())["candidate_state"], "candidate")

    def test_candidate_profile_has_only_contract_fields_and_actual_digest(self):
        data = wav()
        profile, intake = prepare_scoped(data, capabilities(), "voice-b", "旁白B")
        self.assertEqual(profile["reference"]["sha256"], hashlib.sha256(data).hexdigest())
        self.assertEqual(set(profile), {"pending_voice_binding", "schema_version", "voice_id", "label", "engine", "model_manifest_sha256", "reference", "candidate_state", "listening_review"})
        self.assertEqual((profile["candidate_state"], profile["listening_review"]), ("candidate", "pending"))
        self.assertFalse(intake["remote_membership_verified"])
        self.assertIsNone(intake["transcript"])

    def test_pcm24_extensible_is_supported(self):
        data = wav(width=3)
        pcm = data[44:]
        fmt = struct.pack("<HHIIHHHHI", 0xfffe, 1, 16000, 48000, 3, 24, 22, 24, 4) + bytes.fromhex("0100000000001000800000aa00389b71")
        chunks = b"fmt " + struct.pack("<I", len(fmt)) + fmt + b"data" + struct.pack("<I", len(pcm)) + pcm
        extensible = b"RIFF" + struct.pack("<I", len(chunks) + 4) + b"WAVE" + chunks
        self.assertEqual(inspect_reference(extensible)["frames"], 16000)

    def test_rejects_silence_stereo_short_long_and_truncated_sources(self):
        for data in (wav(sample=0), wav(channels=2), wav(seconds=.9), wav(seconds=15.1), wav()[:-1], b"not audio"):
            with self.subTest(size=len(data)), self.assertRaises(ValueError):
                inspect_reference(data)

    def test_rejects_truncated_data_even_if_riff_length_is_patched(self):
        data = bytearray(wav()[:-10])
        struct.pack_into("<I", data, 4, len(data) - 8)
        with self.assertRaisesRegex(ValueError, "truncated WAV chunk"):
            inspect_reference(bytes(data))

    def test_rejects_wrong_ids_and_missing_model_digest(self):
        for voice, reference, caps in (("../other", sidecar(wav()), capabilities()), ("ok", {"artifact_id": "fake"}, capabilities()), ("ok", sidecar(wav()), {})):
            with self.assertRaises(ValueError):
                prepare(wav(), reference, caps, voice, "test", project_id=ref()["store_id"], revision_id=ref()["artifact_id"])

    def test_current_limits_and_clipping_are_not_hidden(self):
        caps = capabilities()
        caps["reference_seconds"]["min"] = 2
        with self.assertRaises(ValueError):
            prepare_scoped(wav(), caps, "test", "test")
        _, intake = prepare_scoped(wav(sample=32767), capabilities(), "test", "test")
        self.assertGreater(intake["reference"]["clipped_samples"], 0)
        self.assertIn("reference_contains_full_scale_samples", intake["warnings"])

    def test_cli_refuses_overwrite_without_changing_prior_profile(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "reference.wav").write_bytes(wav())
            (root / "reference.wav.json").write_text(json.dumps(sidecar((root / "reference.wav").read_bytes())))
            (root / "caps.json").write_text(json.dumps(capabilities()))
            command = [sys.executable, str(SCRIPTS / "prepare_voice_profile.py"), "--reference", str(root / "reference.wav"), "--project-id", ref()["store_id"], "--revision-id", ref()["artifact_id"], "--capabilities", str(root / "caps.json"), "--voice-id", "test", "--label", "Test", "--out", str(root / "out")]
            self.assertEqual(subprocess.run(command, capture_output=True).returncode, 0)
            before = (root / "out/profile.json").read_bytes()
            self.assertEqual(subprocess.run(command, capture_output=True).returncode, 1)
            self.assertEqual((root / "out/profile.json").read_bytes(), before)

    def test_duplicate_json_key_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "input.json"
            path.write_text('{"voice_id":"a","voice_id":"b"}')
            with self.assertRaisesRegex(ValueError, "duplicate"):
                read_json(path)


class MorphInputTests(unittest.TestCase):
    def test_same_text_provenance_accepts_distinct_voices(self):
        base, donor = wav(), wav(sample=1000)
        a, b = verify_pair(base, donor, generation(base), generation(donor), .35)
        self.assertNotEqual(a["sha256"], b["sha256"])

    def test_mismatch_text_hash_rate_and_weight_fail_before_rendering(self):
        base, donor = wav(), wav(sample=1000)
        cases = [(donor, generation(donor, "不同文本。"), .35),
                 (donor, generation(base), .35),
                 (wav(rate=22050), generation(wav(rate=22050)), .35),
                 (donor, generation(donor), float("nan")),
                 (donor, generation(donor), 0)]
        for audio, proof, weight in cases:
            with self.subTest(weight=weight), self.assertRaises(ValueError):
                verify_pair(base, audio, generation(base), proof, weight)


if __name__ == "__main__":
    unittest.main()
