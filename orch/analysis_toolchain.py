"""Pinned, content-addressed analysis tool installation and readiness."""

from __future__ import annotations

from dataclasses import dataclass
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
from typing import Any
from urllib.request import urlopen
import zipfile

from orch.profile import ProfileError


SCHEMA_VERSION = 1
_SOURCE_ROOT = Path(__file__).resolve().parents[1]
_WHEEL_ROOT = Path(__file__).resolve().parent / "_runtime"
PLUGIN_ROOT = (
    _SOURCE_ROOT
    if (_SOURCE_ROOT / "scripts" / "analysis-tools.lock.json").is_file()
    else _WHEEL_ROOT
)
DEFAULT_MANIFEST = PLUGIN_ROOT / "scripts" / "analysis-tools.lock.json"
_TOOLS = frozenset({"ripgrep", "ast-grep", "opengrep", "serena"})
_KINDS = frozenset({"raw", "tar.gz", "wheel-script", "python-lock"})
_SHA = frozenset("0123456789abcdef")


class AnalysisToolchainError(ProfileError):
    """A closed analysis-tool contract could not be satisfied."""

    def __init__(self, code: str, detail: str):
        self.code = code
        super().__init__(f"{code}: {detail}")


@dataclass(frozen=True)
class PlatformIdentity:
    key: str
    system: str
    machine: str
    glibc_version: str | None


@dataclass(frozen=True)
class Artifact:
    tool: str
    version: str
    url: str
    sha256: str
    kind: str
    member: str | None
    executable: str
    version_args: tuple[str, ...]
    version_contains: str


@dataclass(frozen=True)
class PlatformArtifacts:
    artifacts: tuple[Artifact, ...]


@dataclass(frozen=True)
class VendoredWheel:
    name: str
    version: str
    path: str
    sha256: str
    source_url: str
    source_sha256: str
    build_toolchain: str
    license: str
    license_provenance: str


@dataclass(frozen=True)
class AnalysisManifest:
    schema_version: int
    bootstrap_format: int
    python_requirements: str | None
    vendored_wheels: tuple[VendoredWheel, ...]
    platforms: dict[str, PlatformArtifacts]
    raw: bytes


def _closed(value: Any, keys: set[str], label: str) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != keys:
        raise AnalysisToolchainError(
            "manifest-invalid", f"{label} keys must exactly equal {sorted(keys)}"
        )
    return value


def _digest(value: str, label: str) -> str:
    if len(value) != 64 or any(char not in _SHA for char in value):
        raise AnalysisToolchainError("manifest-invalid", f"{label} is not SHA-256")
    return value


def load_manifest(path: Path = DEFAULT_MANIFEST) -> AnalysisManifest:
    try:
        raw = path.read_bytes()
        payload = json.loads(raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AnalysisToolchainError("manifest-invalid", str(exc)) from exc
    root = _closed(payload, {
        "schema_version", "bootstrap_format", "python_requirements",
        "vendored_wheels", "platforms",
    }, "manifest")
    if root["schema_version"] != SCHEMA_VERSION:
        raise AnalysisToolchainError("manifest-invalid", "unsupported schema_version")
    if type(root["bootstrap_format"]) is not int or root["bootstrap_format"] < 1:
        raise AnalysisToolchainError("manifest-invalid", "invalid bootstrap_format")
    requirements = root["python_requirements"]
    if requirements is not None and (not isinstance(requirements, str) or not requirements):
        raise AnalysisToolchainError("manifest-invalid", "invalid python_requirements")

    wheels: list[VendoredWheel] = []
    if not isinstance(root["vendored_wheels"], list):
        raise AnalysisToolchainError("manifest-invalid", "vendored_wheels must be an array")
    wheel_keys = {
        "name", "version", "path", "sha256", "source_url", "source_sha256",
        "build_toolchain", "license", "license_provenance",
    }
    for index, item in enumerate(root["vendored_wheels"]):
        item = _closed(item, wheel_keys, f"vendored_wheels[{index}]")
        if any(not isinstance(item[key], str) or not item[key] for key in wheel_keys):
            raise AnalysisToolchainError("manifest-invalid", "invalid vendored wheel field")
        _digest(item["sha256"], "vendored wheel sha256")
        _digest(item["source_sha256"], "vendored wheel source_sha256")
        wheels.append(VendoredWheel(**item))

    if not isinstance(root["platforms"], dict) or not root["platforms"]:
        raise AnalysisToolchainError("manifest-invalid", "platforms must be a non-empty object")
    platforms: dict[str, PlatformArtifacts] = {}
    artifact_keys = {
        "tool", "version", "url", "sha256", "kind", "member", "executable",
        "version_args", "version_contains",
    }
    for key, platform_value in root["platforms"].items():
        platform_value = _closed(platform_value, {"artifacts"}, f"platform {key}")
        if not isinstance(platform_value["artifacts"], list):
            raise AnalysisToolchainError("manifest-invalid", "artifacts must be an array")
        artifacts: list[Artifact] = []
        for item in platform_value["artifacts"]:
            item = _closed(item, artifact_keys, f"artifact in {key}")
            strings = ("tool", "version", "url", "sha256", "kind", "executable", "version_contains")
            if any(not isinstance(item[name], str) or not item[name] for name in strings):
                raise AnalysisToolchainError("manifest-invalid", "invalid artifact field")
            if item["tool"] not in _TOOLS or item["kind"] not in _KINDS:
                raise AnalysisToolchainError("manifest-invalid", "unknown tool or artifact kind")
            if item["member"] is not None and not isinstance(item["member"], str):
                raise AnalysisToolchainError("manifest-invalid", "invalid archive member")
            if not isinstance(item["version_args"], list) or not all(
                isinstance(arg, str) and arg for arg in item["version_args"]
            ):
                raise AnalysisToolchainError("manifest-invalid", "invalid version_args")
            _digest(item["sha256"], "artifact sha256")
            artifacts.append(Artifact(**{**item, "version_args": tuple(item["version_args"])}))
        if {artifact.tool for artifact in artifacts} != _TOOLS or len(artifacts) != 4:
            raise AnalysisToolchainError("manifest-invalid", f"platform {key} must define four tools")
        platforms[key] = PlatformArtifacts(tuple(artifacts))
    return AnalysisManifest(
        root["schema_version"], root["bootstrap_format"], requirements,
        tuple(wheels), platforms, raw,
    )


def _version_tuple(value: str) -> tuple[int, ...]:
    try:
        return tuple(int(part) for part in value.split("."))
    except ValueError as exc:
        raise AnalysisToolchainError("unsupported-platform", f"invalid glibc version {value!r}") from exc


def classify_platform(
    system: str | None = None,
    machine: str | None = None,
    libc: tuple[str, str] | None = None,
) -> PlatformIdentity:
    system = platform.system() if system is None else system
    machine = platform.machine() if machine is None else machine
    if system == "Darwin" and machine in {"arm64", "x86_64"}:
        return PlatformIdentity(f"darwin-{machine}", system, machine, None)
    libc_name, libc_version = platform.libc_ver() if libc is None else libc
    normalized = libc_name.lower()
    if system == "Linux" and machine in {"aarch64", "arm64", "x86_64"}:
        if normalized not in {"glibc", "gnu libc"} or _version_tuple(libc_version) < (2, 28):
            raise AnalysisToolchainError(
                "unsupported-platform", "Linux requires glibc >=2.28"
            )
        arch = "arm64" if machine in {"aarch64", "arm64"} else "x86_64"
        return PlatformIdentity(f"linux-glibc-{arch}", system, machine, libc_version)
    raise AnalysisToolchainError(
        "unsupported-platform", f"unsupported system/architecture {system}/{machine}"
    )


def default_data_root(environ: dict[str, str] | None = None) -> Path:
    source = os.environ if environ is None else environ
    if source.get("ORCH_ANALYSIS_DATA"):
        return Path(source["ORCH_ANALYSIS_DATA"]).expanduser()
    if source.get("CLAUDE_PLUGIN_DATA"):
        return Path(source["CLAUDE_PLUGIN_DATA"]).expanduser() / "analysis-tools"
    return Path.home() / ".local" / "share" / "cmux-orchestrate" / "analysis-tools"


def _fingerprint(manifest: AnalysisManifest, identity: PlatformIdentity) -> str:
    digest = hashlib.sha256()
    parts = [
        manifest.raw,
        identity.key.encode(),
        str(manifest.bootstrap_format).encode(),
        sys.implementation.name.encode(),
        platform.python_version().encode(),
        str(Path(sys.executable).resolve()).encode(),
    ]
    if manifest.python_requirements:
        parts.append((PLUGIN_ROOT / manifest.python_requirements).read_bytes())
    for wheel in manifest.vendored_wheels:
        parts.append((PLUGIN_ROOT / wheel.path).read_bytes())
    for part in parts:
        digest.update(len(part).to_bytes(8, "big"))
        digest.update(part)
    return digest.hexdigest()


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _status_for_env(env_dir: Path, fingerprint: str) -> dict[str, Any]:
    ready = env_dir / ".analysis-tools-ready.json"
    if not env_dir.exists():
        return {
            "schema_version": SCHEMA_VERSION, "state": "missing",
            "code": "analysis-tools-not-installed",
            "remediation": "orch analysis-tools setup",
        }
    try:
        payload = json.loads(ready.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {"schema_version": SCHEMA_VERSION, "state": "invalid", "code": "readiness-invalid", "detail": str(exc)}
    if payload.get("schema_version") != SCHEMA_VERSION or payload.get("fingerprint") != fingerprint:
        return {"schema_version": SCHEMA_VERSION, "state": "invalid", "code": "readiness-mismatch"}
    tools = payload.get("tools")
    if not isinstance(tools, dict) or set(tools) != _TOOLS:
        return {"schema_version": SCHEMA_VERSION, "state": "invalid", "code": "readiness-invalid"}
    for name, evidence in tools.items():
        path = Path(evidence.get("path", ""))
        if not path.is_absolute() or not path.is_relative_to(env_dir) or not path.is_file():
            return {"schema_version": SCHEMA_VERSION, "state": "invalid", "code": "executable-missing", "tool": name}
        if _sha256(path) != evidence.get("sha256"):
            return {"schema_version": SCHEMA_VERSION, "state": "invalid", "code": "executable-digest-mismatch", "tool": name}
        version_command = [str(path), *evidence["version_args"]]
        if name == "serena" and (env_dir / "bin" / "python").is_file():
            version_command = [
                str(env_dir / "bin" / "python"), "-P", "-c",
                "from serena.cli import top_level; top_level()",
                *evidence["version_args"],
            ]
        result = subprocess.run(
            version_command, capture_output=True, text=True, check=False, timeout=30
        )
        output = result.stdout + result.stderr
        if result.returncode != 0 or evidence["version_contains"] not in output:
            return {"schema_version": SCHEMA_VERSION, "state": "invalid", "code": "executable-version-mismatch", "tool": name}
    return payload


def toolchain_status(
    *, manifest_path: Path = DEFAULT_MANIFEST, data_root: Path | None = None,
    platform_identity: PlatformIdentity | None = None,
) -> dict[str, Any]:
    manifest = load_manifest(manifest_path)
    identity = classify_platform() if platform_identity is None else platform_identity
    if identity.key not in manifest.platforms:
        raise AnalysisToolchainError("unsupported-platform", f"manifest has no {identity.key}")
    fingerprint = _fingerprint(manifest, identity)
    root = default_data_root() if data_root is None else data_root
    return _status_for_env(root / "envs" / fingerprint, fingerprint)


def _download(url: str, destination: Path, expected: str) -> None:
    digest = hashlib.sha256()
    try:
        with urlopen(url, timeout=60) as response, destination.open("wb") as stream:
            while chunk := response.read(1024 * 1024):
                digest.update(chunk)
                stream.write(chunk)
    except OSError as exc:
        raise AnalysisToolchainError("artifact-download-failed", f"{url}: {exc}") from exc
    if digest.hexdigest() != expected:
        raise AnalysisToolchainError("artifact-digest-mismatch", url)


def _install_artifact(artifact: Artifact, download: Path, target: Path) -> None:
    if artifact.kind == "raw":
        shutil.copyfile(download, target)
    elif artifact.kind == "tar.gz":
        with tarfile.open(download, "r:gz") as archive:
            try:
                member = archive.getmember(artifact.member or "")
                stream = archive.extractfile(member)
            except (KeyError, OSError) as exc:
                raise AnalysisToolchainError("artifact-member-missing", artifact.tool) from exc
            if stream is None or not member.isfile():
                raise AnalysisToolchainError("artifact-member-unsafe", artifact.tool)
            with stream, target.open("wb") as output:
                shutil.copyfileobj(stream, output)
    elif artifact.kind == "wheel-script":
        with zipfile.ZipFile(download) as archive:
            try:
                info = archive.getinfo(artifact.member or "")
                with archive.open(info) as stream, target.open("wb") as output:
                    shutil.copyfileobj(stream, output)
            except (KeyError, OSError) as exc:
                raise AnalysisToolchainError("artifact-member-missing", artifact.tool) from exc
    else:
        raise AnalysisToolchainError("artifact-kind-invalid", artifact.kind)
    target.chmod(0o755)


def _verify_vendor(manifest: AnalysisManifest) -> None:
    for wheel in manifest.vendored_wheels:
        path = PLUGIN_ROOT / wheel.path
        if not path.is_file() or _sha256(path) != wheel.sha256:
            raise AnalysisToolchainError("vendored-wheel-mismatch", wheel.path)


def _relocate_venv_scripts(stage: Path, final: Path) -> None:
    """Rewrite pip console-script shebangs before the staged venv is published."""
    prefix = f"#!{stage}".encode()
    replacement = f"#!{final}".encode()
    for candidate in (stage / "bin").iterdir():
        if not candidate.is_file() or candidate.is_symlink():
            continue
        raw = candidate.read_bytes()
        if raw.startswith(prefix):
            candidate.write_bytes(replacement + raw[len(prefix):])
            candidate.chmod(candidate.stat().st_mode | 0o755)


def setup_toolchain(
    *, manifest_path: Path = DEFAULT_MANIFEST, data_root: Path | None = None,
    platform_identity: PlatformIdentity | None = None,
) -> dict[str, Any]:
    manifest = load_manifest(manifest_path)
    identity = classify_platform() if platform_identity is None else platform_identity
    if identity.key not in manifest.platforms:
        raise AnalysisToolchainError("unsupported-platform", f"manifest has no {identity.key}")
    _verify_vendor(manifest)
    fingerprint = _fingerprint(manifest, identity)
    root = default_data_root() if data_root is None else data_root
    env_dir = root / "envs" / fingerprint
    current = _status_for_env(env_dir, fingerprint)
    if current["state"] == "ready":
        return current
    if current["state"] == "invalid":
        raise AnalysisToolchainError(current["code"], str(env_dir))
    (root / "envs").mkdir(parents=True, exist_ok=True)
    (root / "staging").mkdir(parents=True, exist_ok=True)
    lock_path = root / "setup.lock"
    with lock_path.open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        current = _status_for_env(env_dir, fingerprint)
        if current["state"] == "ready":
            return current
        stage = Path(tempfile.mkdtemp(prefix=f"{fingerprint}.", dir=root / "staging"))
        try:
            bin_dir = stage / "bin"
            downloads = stage / "downloads"
            bin_dir.mkdir()
            downloads.mkdir()
            artifacts = manifest.platforms[identity.key].artifacts
            if any(item.kind == "python-lock" for item in artifacts):
                if not manifest.python_requirements:
                    raise AnalysisToolchainError("manifest-invalid", "python-lock requires requirements")
                subprocess.run([sys.executable, "-P", "-m", "venv", str(stage)], check=True)
                command = [
                    str(bin_dir / "python"), "-P", "-m", "pip", "install",
                    "--disable-pip-version-check", "--require-hashes",
                    "--only-binary=:all:",
                ]
                for wheel in manifest.vendored_wheels:
                    command.extend(("--find-links", str((PLUGIN_ROOT / wheel.path).parent)))
                command.extend(("-r", str(PLUGIN_ROOT / manifest.python_requirements)))
                result = subprocess.run(command, capture_output=True, text=True, check=False)
                if result.returncode != 0:
                    raise AnalysisToolchainError("python-wheel-install-failed", result.stderr.strip())
                _relocate_venv_scripts(stage, env_dir)
            tools: dict[str, Any] = {}
            for artifact in artifacts:
                target = bin_dir / artifact.executable
                if artifact.kind != "python-lock":
                    download = downloads / f"{artifact.tool}.artifact"
                    _download(artifact.url, download, artifact.sha256)
                    _install_artifact(artifact, download, target)
                if not target.is_file():
                    raise AnalysisToolchainError("executable-missing", artifact.tool)
                version_command = [str(target), *artifact.version_args]
                if artifact.kind == "python-lock":
                    # Console-script shebangs already name the final immutable
                    # path, which intentionally does not exist before publish.
                    version_command = [
                        str(bin_dir / "python"), "-P", "-c",
                        "from serena.cli import top_level; top_level()",
                        *artifact.version_args,
                    ]
                result = subprocess.run(version_command, capture_output=True, text=True, check=False, timeout=30)
                if result.returncode != 0 or artifact.version_contains not in result.stdout + result.stderr:
                    raise AnalysisToolchainError("executable-version-mismatch", artifact.tool)
                tools[artifact.tool] = {
                    "path": str(env_dir / "bin" / artifact.executable),
                    "sha256": _sha256(target),
                    "version": artifact.version,
                    "version_args": list(artifact.version_args),
                    "version_contains": artifact.version_contains,
                }
            shutil.rmtree(downloads)
            payload = {
                "schema_version": SCHEMA_VERSION, "state": "ready",
                "fingerprint": fingerprint, "platform": identity.key,
                "environment": str(env_dir), "tools": tools,
            }
            (stage / ".analysis-tools-ready.json").write_text(
                json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n",
                encoding="utf-8",
            )
            os.rename(stage, env_dir)
            return _status_for_env(env_dir, fingerprint)
        except BaseException:
            shutil.rmtree(stage, ignore_errors=True)
            raise
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)
