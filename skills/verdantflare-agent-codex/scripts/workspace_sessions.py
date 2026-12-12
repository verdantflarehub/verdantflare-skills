"""Manage the optional, reversible Windows VS Code workspace-session UI patch."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import tempfile
import shutil
import subprocess
import sys

RESOURCES = Path(__file__).resolve().parent.parent / "resources" / "workspace-sessions"
SIDECAR = "webview/assets/verdantflare-workspace-sessions.mjs"


class PatchError(RuntimeError):
    pass


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def atomic_write(path: Path, data: bytes) -> None:
    fd, name = tempfile.mkstemp(prefix=".vf-sessions-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def render_header(original: bytes, adapter: dict | None = None) -> bytes:
    text = original.decode("utf-8")
    replacements = [
        ("wi as z,", "wi as vfRawQuery,"),
        ("IN as lt,", "IN as vfRawCloud,"),
        ("function kn(e,t,n){let r=Xe()", "function kn(e,t,n){let vfContext=vfUseContext();let r=Xe()"),
        ("clientThreadIdsByConversationId:c}),u.current)",
         "clientThreadIdsByConversationId:c}).filter(task=>vfAllowsTask(task,vfContext.roots,vfContext.canonical)),u.current)"),
        ("[e,n,c,l,t,r,i])", "[e,n,c,l,t,r,i,vfContext])"),
        ("o=i===void 0||i,c=te()", "o=false,c=te()"),
        ("children:[M,N,F]", "children:[M,vfNoticeElement(),N,F]"),
    ]
    if adapter is not None:
        replacements = adapter.get("replacements", replacements)
    for old, new in replacements:
        if text.count(old) != 1:
            raise PatchError("Unsupported header structure; no files changed")
        text = text.replace(old, new, 1)
    bindings = (adapter or {}).get("bindings", "bindings.js.txt")
    return (RESOURCES.joinpath(bindings).read_text("utf-8") + "\n" + text).encode("utf-8")


def discover_extension() -> Path:
    root = Path.home() / ".vscode/extensions"
    obsolete = json.loads((root / ".obsolete").read_text("utf-8")) if (root / ".obsolete").exists() else {}
    candidates = [p for p in root.glob("openai.chatgpt-*") if p.is_dir() and not obsolete.get(p.name)]
    if not candidates:
        raise PatchError("No active Codex VS Code extension found")
    # VS Code's registry identifies the selected installation, unlike directory mtime.
    registry = root / "extensions.json"
    if registry.exists():
        selected = [item.get("relativeLocation") for item in json.loads(registry.read_text("utf-8"))
                    if item.get("identifier", {}).get("id") == "openai.chatgpt"]
        active = [p for p in candidates if p.name in selected]
        if len(active) == 1:
            return active[0].resolve()
    if len(candidates) != 1:
        raise PatchError("Multiple Codex installations; specify --extension")
    return candidates[0].resolve()


def installation_status(extension: Path) -> dict:
    """Read-only status for installers, including when patching was not requested."""
    try:
        patch = select_patch(extension)
        return {"status": patch.probe(), "version": patch.adapter["version"]}
    except PatchError as error:
        return {"status": "blocked", "reason": str(error)}
    except (OSError, ValueError, KeyError):
        return {"status": "blocked", "reason": "Invalid or unreadable installation/state files"}


class Patch:
    def __init__(self, extension: Path, state_root: Path | None = None):
        self.extension = extension.resolve(strict=True)
        self.adapter = json.loads((RESOURCES / "adapter.json").read_text("utf-8"))
        version = json.loads((self.extension / "package.json").read_text("utf-8")).get("version")
        for candidate in RESOURCES.glob("adapter-*.json"):
            adapter = json.loads(candidate.read_text("utf-8"))
            if adapter["version"] == version:
                self.adapter = adapter
                break
        base = state_root or Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local/share")) / "verdantflare-agent-codex/workspace-sessions"
        self.state = base.resolve() / sha(str(self.extension).casefold().encode())[:20]
        self.target = self.extension / self.adapter["target"]
        self.sidecar = self.extension / SIDECAR
        self.manifest_path = self.state / "manifest.json"
        self.backup = self.state / "original-header.js"

    def check_environment(self):
        if os.name != "nt":
            raise PatchError("This adapter supports Windows local VS Code only")
        package = json.loads((self.extension / "package.json").read_text("utf-8"))
        if package.get("publisher") != "openai" or package.get("name") != "chatgpt":
            raise PatchError("Not the OpenAI Codex extension")
        if package.get("version") != self.adapter["version"]:
            raise PatchError(f"Workspace-session patch is not adapted to extension {package.get('version')}; no files changed")
        for relative, expected in self.adapter["dependencies"].items():
            path = self.extension / relative
            if not path.is_file() or sha(path.read_bytes()) != expected:
                raise PatchError("Extension dependency changed; no files changed")

    def manifest(self):
        if not self.manifest_path.exists():
            return None
        result = json.loads(self.manifest_path.read_text("utf-8"))
        if result.get("version") != self.adapter["version"] or result.get("original") != self.adapter["target_sha256"]:
            raise PatchError("Invalid patch manifest")
        if not self.backup.is_file() or sha(self.backup.read_bytes()) != result["original"]:
            raise PatchError("Backup integrity check failed")
        return result

    def probe(self):
        self.check_environment()
        current = sha(self.target.read_bytes())
        manifest = self.manifest()
        sidecar = sha(self.sidecar.read_bytes()) if self.sidecar.exists() else None
        if current == self.adapter["target_sha256"] and sidecar is None:
            self.render(self.target.read_bytes())
            return "compatible"
        if manifest and current == manifest["patched"] and sidecar == manifest["sidecar"]:
            expected = sha(self.render(self.backup.read_bytes()))
            resource = sha((RESOURCES / "filter.mjs").read_bytes())
            return "installed" if expected == current and resource == sidecar else "installed-older-patch"
        if manifest and current in (manifest["original"], manifest["patched"]) and sidecar in (None, manifest["sidecar"]):
            return "interrupted"
        raise PatchError("Extension files differ from known original/patch; refusing overwrite")

    @contextmanager
    def lock(self):
        self.state.mkdir(parents=True, exist_ok=True)
        path = self.state / "operation.lock"
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError as exc:
            raise PatchError("Another patch operation or interrupted lock exists; inspect before retrying") from exc
        try:
            with os.fdopen(fd, "w") as stream:
                stream.write(str(os.getpid()))
            yield
        finally:
            path.unlink(missing_ok=True)

    def render(self, original: bytes) -> bytes:
        # Preserve the legacy adapter and its existing backup hashes exactly.
        if "replacements" not in self.adapter:
            return render_header(original)
        return render_header(original, self.adapter)

    def apply(self):
        with self.lock():
            status = self.probe()
            if status == "installed":
                return "already-installed"
            if status != "compatible":
                raise PatchError("Rollback the known patch before applying this revision")
            original = self.target.read_bytes()
            patched = self.render(original)
            sidecar = (RESOURCES / "filter.mjs").read_bytes()
            atomic_write(self.backup, original)
            manifest = {"version": self.adapter["version"], "original": sha(original),
                        "patched": sha(patched), "sidecar": sha(sidecar)}
            atomic_write(self.manifest_path, (json.dumps(manifest, indent=2) + "\n").encode())
            # Recheck immediately before writing; preserve unrelated concurrent edits.
            if self.target.read_bytes() != original or self.sidecar.exists():
                raise PatchError("Extension changed during preparation; no extension files changed")
            try:
                atomic_write(self.sidecar, sidecar)
                atomic_write(self.target, patched)
                if self.probe() != "installed":
                    raise PatchError("Patch verification failed")
            except BaseException:
                self._restore_known(manifest)
                raise
            return "installed-reload-required"

    def _restore_known(self, manifest):
        current = sha(self.target.read_bytes())
        sidecar = sha(self.sidecar.read_bytes()) if self.sidecar.exists() else None
        if current not in (manifest["original"], manifest["patched"]) or sidecar not in (None, manifest["sidecar"]):
            raise PatchError("Concurrent extension change; recovery stopped to preserve it")
        original = self.backup.read_bytes()
        if sha(original) != manifest["original"]:
            raise PatchError("Backup integrity check failed")
        if current != manifest["original"]:
            atomic_write(self.target, original)
        if self.sidecar.exists():
            self.sidecar.unlink()

    def rollback(self):
        with self.lock():
            self.check_environment()
            manifest = self.manifest()
            if manifest is None:
                if self.probe() == "compatible":
                    return "not-installed"
                raise PatchError("No verified original backup")
            self._restore_known(manifest)
            if self.probe() != "compatible":
                raise PatchError("Rollback verification failed")
            return "restored-reload-required"


def node_run(args, data):
    bundled = Path.home() / ".cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node.exe"
    node = bundled if bundled.is_file() else shutil.which("node")
    if not node:
        raise PatchError("Node with bundled Acorn required")
    try:
        return subprocess.run([node, *args], input=data, capture_output=True, check=True, timeout=25,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except subprocess.SubprocessError as exc:
        raise PatchError("AST or syntax verification failed") from exc


def transform(data):
    return node_run(["--expose-internals", RESOURCES / "rspack.cjs"], data)


class BundlePatch(Patch):
    """One transaction for both copies of Header and the shared filter."""

    def __init__(self, extension, state_root=None):
        super().__init__(extension, state_root)
        self.directory = self.extension / "webview/assets/async"
        spec = json.loads((RESOURCES / "rspack.json").read_bytes())
        self.headers = spec["headers"]
        self.files = {name: self.directory / name for name in self.headers}
        self.files["filter"] = self.sidecar
        pkg = json.loads((self.extension / "package.json").read_bytes())
        version = pkg["version"]
        self.profile = next((v for v, deps in spec["profiles"].items()
                             if all((self.directory / name).is_file() for name in deps)), None)
        if self.profile is None:
            raise PatchError("Unrecognized dependencies; run analyze")
        deps = spec["manager"] | spec["profiles"][self.profile]
        self.adapter = {"version": version, "dependencies": {
            "webview/assets/async/" + name: digest for name, digest in deps.items()}}
        self.manifest_path = self.state / "bundle.json"

    def original(self):
        return {k: (self.state / k).read_bytes() for k in self.headers}

    def snapshot(self):
        if any(p.resolve() != p for p in self.files.values()):
            raise PatchError("Unexpected linked asset")
        return {k: sha(p.read_bytes()) if p.exists() else None for k, p in self.files.items()}

    def recipe(self):
        return [sha((RESOURCES / name).read_bytes()) for name in ("filter.mjs", "rspack.cjs")]

    def probe(self):
        self.check_environment()
        current = self.snapshot()
        clean = self.headers | {"filter": None}
        if current == clean:
            return "compatible"
        if not self.manifest_path.exists():
            raise PatchError("Unknown assets; run analyze")
        record = json.loads(self.manifest_path.read_bytes())
        if (record["version"] != self.adapter["version"] or
                {k: sha(b) for k, b in self.original().items()} != self.headers):
            raise PatchError("Backup or version mismatch")
        if any(current[k] not in (clean[k], record["patched"][k]) for k in current):
            raise PatchError("Unrecognized asset changes")
        if current != record["patched"]:
            return "interrupted"
        return "installed" if record["recipe"] == self.recipe() else "installed-older-patch"

    def restore(self):
        if self.probe() == "compatible":
            return
        before = self.snapshot()
        for key, data in self.original().items():
            if sha(data) != self.headers[key] or sha(self.files[key].read_bytes()) != before[key]:
                raise PatchError("Concurrent change during recovery")
            atomic_write(self.files[key], data)
        if self.sidecar.exists():
            if sha(self.sidecar.read_bytes()) != before["filter"]:
                raise PatchError("Filter changed during recovery")
            self.sidecar.unlink()
        if self.probe() != "compatible":
            raise PatchError("Restore verification failed")

    def rollback(self):
        with self.lock():
            if self.probe() == "compatible":
                return "not-installed"
            self.restore()
            return "restored-reload-required"

    def apply(self):
        with self.lock():
            status = self.probe()
            if status == "installed":
                return "already-installed"
            if status != "compatible":
                raise PatchError("Rollback required")
            recipe = self.recipe()
            original = {k: self.files[k].read_bytes() for k in self.headers}
            outputs = {"filter": (RESOURCES / "filter.mjs").read_bytes()}
            node_run(["--input-type=module", "--check"], outputs["filter"])
            for k, data in original.items():
                if sha(data) != self.headers[k]:
                    raise PatchError("Original changed")
                outputs[k] = transform(data)
            if recipe != self.recipe() or self.probe() != "compatible":
                raise PatchError("Assets changed during preparation")
            for k, data in original.items():
                atomic_write(self.state / k, data)
            record = dict(version=self.adapter["version"], recipe=recipe,
                          patched={k: sha(data) for k, data in outputs.items()})
            atomic_write(self.manifest_path, json.dumps(record).encode())
            try:
                for k, data in outputs.items():
                    target = self.files[k]
                    changed = target.exists() if k == "filter" else target.read_bytes() != original[k]
                    if changed:
                        raise PatchError("Concurrent edit")
                    atomic_write(target, data)
                if self.probe() != "installed":
                    raise PatchError("Write verification failed")
            except BaseException:
                self.restore()
                raise
            return "installed-reload-required"


def select_patch(extension, state_root=None):
    if (extension / "webview/assets/async").is_dir():
        return BundlePatch(extension, state_root)
    return Patch(extension, state_root)


def analyze(extension):
    candidates = {}
    for path in (extension / "webview/assets/async").glob("*.js"):
        data = path.read_bytes()
        if b"clientThreadIdsByConversationId" in data and b"codex.recentTasksMenu.searchEmpty" in data:
            try:
                transform(data)
                result = "candidate"
            except PatchError:
                result = "needs-review"
            candidates[path.name] = {"sha256": sha(data), "ast": result}
    return {"status": "review-required", "headers": candidates}



def watch(action):
    root = Path(os.environ["LOCALAPPDATA"]) / "verdantflare-agent-codex/workspace-sessions"
    root.mkdir(parents=True, exist_ok=True)
    if action != "watch":
        python = Path(sys.executable).with_name("pythonw.exe")
        if not python.is_file():
            raise PatchError("pythonw.exe required")
        command = r"""
$ErrorActionPreference='Stop'
$name='VerdantFlare-Codex-WorkspaceSessions'
$user=[Security.Principal.WindowsIdentity]::GetCurrent().Name
$existing=Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
if($existing -and $existing.Description -ne 'VerdantFlare workspace sessions'){throw 'Task name occupied'}
if($env:VF_ACTION -eq 'watch-remove'){
  if($existing){Unregister-ScheduledTask -TaskName $name -Confirm:$false}
  exit 0
}
$a=New-ScheduledTaskAction -Execute $env:VF_PYTHON -Argument ('-B "'+$env:VF_SCRIPT+'" watch')
$t=New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 15)
$l=New-ScheduledTaskTrigger -AtLogOn -User $user
$p=New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$s=New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $name -Description 'VerdantFlare workspace sessions' -Action $a -Trigger $t,$l -Settings $s -Principal $p -Force | Out-Null
"""
        shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        result = subprocess.run([shell, "-NoProfile", "-NonInteractive", "-Command", command],
                                env=dict(os.environ, VF_ACTION=action, VF_PYTHON=str(python),
                                         VF_SCRIPT=str(Path(__file__).resolve())))
        if result.returncode:
            raise PatchError("Scheduled task configuration failed")
        print(json.dumps({"status": action + "-ok"}))
        return 0
    report = {"status": "blocked"}
    try:
        extension = discover_extension()
        report["version"] = json.loads((extension / "package.json").read_bytes())["version"]
        try:
            patch = select_patch(extension)
            report["profile"] = getattr(patch, "profile", None)
            if (patch.state / "paused").exists():
                report["status"] = "paused"
            else:
                report["status"] = patch.apply()
        except PatchError as exc:
            report["reason"] = str(exc)
            if "Unrecognized" in str(exc) or "dependency changed" in str(exc):
                candidate = root / ("candidate-" + sha(str(report["version"]).encode())[:16] + ".json")
                if not candidate.exists():
                    atomic_write(candidate, json.dumps(analyze(extension)).encode())
            raise
    finally:
        atomic_write(root / "watch.json", json.dumps(report).encode())
    return 0



def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["probe", "status", "apply", "rollback", "repair",
                                           "doctor", "analyze", "watch-install", "watch-remove", "watch"])
    parser.add_argument("--extension", type=Path)
    parser.add_argument("--state-root", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.action.startswith("watch"):
            return watch(args.action)
        extension = args.extension or discover_extension()
        if args.action == "analyze":
            print(json.dumps(analyze(extension)))
            return 0
        patch = select_patch(extension, args.state_root)
        if args.action == "rollback":
            patch.state.mkdir(parents=True, exist_ok=True)
            atomic_write(patch.state / "paused", b"manual rollback")
        if args.action == "repair":
            args.action = "apply"
        status = patch.probe() if args.action in ("probe", "status", "doctor") else getattr(patch, args.action)()
        if args.action == "apply":
            (patch.state / "paused").unlink(missing_ok=True)
        print(json.dumps({"status": status, "version": patch.adapter["version"]}))
        return 0
    except (PatchError, OSError, ValueError, KeyError) as error:
        # Do not expose personal paths or third-party exception payloads in logs.
        reason = str(error) if isinstance(error, PatchError) else "Invalid or unreadable installation/state files; no unverified overwrite performed."
        print(json.dumps({"status": "blocked", "reason": reason}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
