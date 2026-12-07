#!/usr/bin/env python3
"""Build a signed WhereHouse ARM64 application release without building a Pi image."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tarfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin

SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")


def version_tuple(value: str) -> tuple[int, int, int]:
    match = SEMVER.fullmatch(value)
    if not match:
        raise SystemExit(f"Invalid version {value!r}; use X.Y.Z or next")
    return tuple(map(int, match.groups()))


def next_version(output: Path) -> str:
    versions = [version_tuple(path.name) for path in output.iterdir()
                if path.is_dir() and SEMVER.fullmatch(path.name)] if output.exists() else []
    major, minor, patch = max(versions, default=(0, 1, -1))
    return f"{major}.{minor}.{patch + 1}"


def run(command: list[str], cwd: Path) -> None:
    subprocess.run(command, cwd=cwd, check=True)


def file_sha256(path: Path) -> str:
    checksum = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            checksum.update(chunk)
    return checksum.hexdigest()


def version_from_ref(value: str) -> str:
    """Return the canonical release version accepted from a CLI value or v-prefixed tag."""
    version = value[1:] if value.startswith("v") else value
    version_tuple(version)
    return version


def main() -> None:
    repository = Path(__file__).resolve().parents[3]
    output = Path(os.environ.get("WHEREHOUSE_RELEASE_OUTPUT_DIR", repository / "dist/releases"))
    requested = sys.argv[1] if len(sys.argv) > 1 else "next"
    version = next_version(output) if requested == "next" else version_from_ref(requested)
    if os.environ.get("WHEREHOUSE_ALLOW_DIRTY") != "1":
        run(["git", "diff", "--quiet"], repository)
        run(["git", "diff", "--cached", "--quiet"], repository)
    signing_key = os.environ.get("WHEREHOUSE_RELEASE_SIGNING_KEY")
    base_url = os.environ.get("WHEREHOUSE_RELEASE_BASE_URL")
    if not signing_key or not Path(signing_key).is_file():
        raise SystemExit("WHEREHOUSE_RELEASE_SIGNING_KEY must name the private release key")
    if not base_url or not base_url.startswith("https://"):
        raise SystemExit("WHEREHOUSE_RELEASE_BASE_URL must be a trusted HTTPS directory URL")
    if os.environ.get("CI") == "true" and requested == "next":
        raise SystemExit("CI releases require an explicit semantic version from a tag")
    release_dir = output / version
    release_dir.mkdir(parents=True, exist_ok=False)
    api_image, web_image = f"wherehouse-api:{version}", f"wherehouse-web:{version}"
    run(["docker", "build", "--platform", "linux/arm64", "--build-arg", f"WHEREHOUSE_VERSION={version}",
         "--build-arg", f"WHEREHOUSE_DROPBOX_APP_KEY={os.environ.get('WHEREHOUSE_DROPBOX_APP_KEY', '')}",
         "-t", api_image, "-f", "backend/Dockerfile", "backend"], repository)
    run([
        "docker", "run", "--rm", "--network", "none", "--entrypoint", "/app/.venv/bin/python",
        api_image, "-c",
        "from app.main import app; assert any(route.path == '/api/v1/health' for route in app.routes if hasattr(route, 'path'))",
    ], repository)
    run(["docker", "build", "--platform", "linux/arm64", "--build-arg", f"WHEREHOUSE_VERSION={version}", "-t", web_image,
         "-f", "deploy/docker/Dockerfile.web", "."], repository)
    runtime = release_dir / f"wherehouse-runtime-{version}.tar"
    run(["docker", "save", "--output", str(runtime), api_image, web_image], repository)
    digest = file_sha256(runtime)
    (release_dir / f"{runtime.name}.sha256").write_text(f"{digest}  {runtime.name}\n")
    updater = release_dir / f"wherehouse-updater-{version}.tar"
    updater_source = repository / "deploy/raspberry-pi/wherehouse-ops"
    with tarfile.open(updater, "w") as bundle:
        bundle.add(updater_source, arcname="wherehouse-ops", recursive=False)
    updater_digest = file_sha256(updater)
    (release_dir / f"{updater.name}.sha256").write_text(f"{updater_digest}  {updater.name}\n")
    manifest = {
        "schemaVersion": 1, "product": "WhereHouse", "version": version,
        "channel": "stable", "architecture": "arm64",
        "minimumApplianceVersion": os.environ.get("WHEREHOUSE_MINIMUM_APPLIANCE_VERSION", "0.1.0"),
        "minimumCurrentVersion": os.environ.get("WHEREHOUSE_MINIMUM_CURRENT_VERSION", "0.1.0"),
        "minimumSchemaRevision": int(os.environ.get("WHEREHOUSE_MINIMUM_SCHEMA_REVISION", "13")),
        "maximumSchemaRevision": int(os.environ.get("WHEREHOUSE_MAXIMUM_SCHEMA_REVISION", "17")),
        "migrationPolicy": "expand-contract",
        "validationScenario": os.environ.get("WHEREHOUSE_RELEASE_VALIDATION_SCENARIO", "normal"),
        "runtimeUrl": urljoin(base_url.rstrip("/") + "/", runtime.name),
        "runtimeSha256": digest, "runtimeSize": runtime.stat().st_size,
        "updaterVersion": version, "updaterUrl": urljoin(base_url.rstrip("/") + "/", updater.name),
        "updaterSha256": updater_digest, "updaterSize": updater.stat().st_size,
        "publishedAt": datetime.now(timezone.utc).isoformat(),
        "releaseNotes": os.environ.get("WHEREHOUSE_RELEASE_NOTES", "WhereHouse application update."),
        "requiresReboot": False, "signatureAlgorithm": "rsa-sha256",
    }
    manifest_path = release_dir / "release.json"
    if manifest["validationScenario"] not in {"normal", "fail-health"}:
        raise SystemExit("WHEREHOUSE_RELEASE_VALIDATION_SCENARIO must be normal or fail-health")
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    run(["openssl", "dgst", "-sha256", "-sign", signing_key, "-out",
         str(release_dir / "release.json.sig"), str(manifest_path)], repository)
    public_key = release_dir / "release-public-key.pem"
    run(["openssl", "pkey", "-in", signing_key, "-pubout", "-out", str(public_key)], repository)
    run(["openssl", "dgst", "-sha256", "-verify", str(public_key), "-signature",
         str(release_dir / "release.json.sig"), str(manifest_path)], repository)
    public_key.unlink()
    expected = [manifest_path, release_dir / "release.json.sig", runtime, updater,
                release_dir / f"{runtime.name}.sha256", release_dir / f"{updater.name}.sha256"]
    if not all(path.is_file() and path.stat().st_size for path in expected):
        raise SystemExit("Release build completed without every expected artifact")
    print(f"Application release complete: {release_dir}")


if __name__ == "__main__":
    main()
