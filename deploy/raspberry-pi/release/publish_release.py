"""Verify a WhereHouse release bundle and publish it through a GitHub draft."""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

from build_release import SEMVER, file_sha256, version_tuple


def verify_checksum(path: Path, name: str) -> str:
    digest = file_sha256(path)
    expected = f"{digest}  {name}\n"
    if path.with_name(f"{name}.sha256").read_text() != expected:
        raise ValueError(f"Checksum does not match {name}")
    return digest


def verify_release(
    directory: Path, tag: str, repository: str, public_key: Path, images: Path | None
) -> dict[str, Path]:
    if not tag.startswith("v"):
        raise ValueError("The release tag must start with v")
    version = tag[1:]
    version_tuple(version)
    manifest = directory / "release.json"
    signature = directory / "release.json.sig"
    subprocess.run(
        [
            "openssl",
            "dgst",
            "-sha256",
            "-verify",
            str(public_key),
            "-signature",
            str(signature),
            str(manifest),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    data = json.loads(manifest.read_text())
    if (
        data.get("product"),
        data.get("version"),
        data.get("architecture"),
        data.get("channel"),
    ) != ("WhereHouse", version, "arm64", "stable"):
        raise ValueError("The OTA manifest does not match the release")
    assets = {manifest.name: manifest, signature.name: signature}
    for role in ("runtime", "updater"):
        name = f"wherehouse-{role}-{version}.tar"
        path = directory / name
        digest = verify_checksum(path, name)
        url = f"https://github.com/{repository}/releases/download/{tag}/{name}"
        if (
            data.get(f"{role}Sha256"),
            data.get(f"{role}Size"),
            data.get(f"{role}Url"),
        ) != (digest, path.stat().st_size, url):
            raise ValueError(f"OTA manifest does not match {name}")
        assets[name] = path
        assets[f"{name}.sha256"] = path.with_name(f"{name}.sha256")

    if images is not None:
        for board in ("pi4", "pi5"):
            name = f"wherehouse-{board}-{version}.img.xz"
            path = images / f"wherehouse-{board}-{version}" / name
            verify_checksum(path, name)
            metadata = path.with_name(f"{name}.json")
            facts = json.loads(metadata.read_text())
            expected = {
                "product": "WhereHouse",
                "version": version,
                "applicationVersion": version,
                "device": board,
                "architecture": "arm64",
                "imageProfile": "production",
                "sshMode": "disabled",
            }
            if any(facts.get(key) != value for key, value in expected.items()):
                raise ValueError(f"Image metadata does not match {name}")
            assets[name] = path
            assets[f"{name}.sha256"] = path.with_name(f"{name}.sha256")
            assets[f"{name}.json"] = metadata
    return assets


def gh(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["gh", "release", *args], check=check, capture_output=True, text=True
    )


def read_release(tag: str, *, check: bool = True) -> dict | None:
    result = gh("view", tag, "--json", "isDraft,assets", check=check)
    return None if result.returncode else json.loads(result.stdout)


def publish(tag: str, assets: dict[str, Path]) -> None:
    expected = {name: f"sha256:{file_sha256(path)}" for name, path in assets.items()}
    published = json.loads(
        gh(
            "list",
            "--exclude-drafts",
            "--exclude-pre-releases",
            "--limit",
            "100",
            "--json",
            "tagName",
        ).stdout
    )
    for item in published:
        other = item["tagName"]
        if (
            other.startswith("v")
            and SEMVER.fullmatch(other[1:])
            and version_tuple(other[1:]) > version_tuple(tag[1:])
        ):
            raise ValueError(f"Newer application release {other} is already published")
    release = read_release(tag, check=False)
    if release is None:
        gh(
            "create",
            tag,
            "--verify-tag",
            "--draft",
            "--title",
            f"WhereHouse {tag[1:]}",
            "--generate-notes",
        )
        release = read_release(tag)
    assert release is not None
    uploaded = {asset["name"]: asset["digest"] for asset in release["assets"]}
    if any(expected.get(name) != digest for name, digest in uploaded.items()):
        raise ValueError(
            "Existing release assets differ from this build. Refusing to replace them."
        )
    if not release["isDraft"]:
        if uploaded == expected:
            return
        raise ValueError("Release is already public. Refusing to add missing assets.")

    missing = [str(path) for name, path in assets.items() if name not in uploaded]
    if missing:
        gh("upload", tag, *missing)
    draft = read_release(tag)
    assert draft is not None
    uploaded = {asset["name"]: asset["digest"] for asset in draft["assets"]}
    if uploaded != expected or not draft["isDraft"]:
        raise ValueError(
            "The GitHub draft does not contain the verified release assets"
        )
    gh("edit", tag, "--draft=false", "--latest")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("tag")
    parser.add_argument("repository")
    parser.add_argument("directory", type=Path)
    parser.add_argument("public_key", type=Path)
    parser.add_argument("--images", type=Path)
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    try:
        assets = verify_release(
            args.directory, args.tag, args.repository, args.public_key, args.images
        )
        if not args.verify_only:
            publish(args.tag, assets)
    except subprocess.CalledProcessError as error:
        raise SystemExit(error.stderr or str(error)) from error
    except (OSError, ValueError) as error:
        raise SystemExit(str(error)) from error


if __name__ == "__main__":
    main()
