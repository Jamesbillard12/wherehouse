#!/usr/bin/env python3
"""Assemble a signed ARM64 PostgreSQL maintenance package from a pinned Docker Official Image."""

import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--minimum-version", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--digest", required=True)
    parser.add_argument("--signing-key", type=Path, required=True)
    parser.add_argument("--public-key", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    versions = args.minimum_version, args.version
    if not all(re.fullmatch(r"17\.(0|[1-9][0-9]{0,3})", version) for version in versions):
        parser.error("Expected PostgreSQL 17 minor versions")
    if int(args.version.split(".")[1]) <= int(args.minimum_version.split(".")[1]):
        parser.error("The target version must be newer than the source version")
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", args.digest):
        parser.error("An immutable Docker Official Image digest is required")

    args.output.mkdir(parents=True)
    source = f"docker.io/library/postgres:{args.version}-bookworm@{args.digest}"
    tag = f"wherehouse-postgresql:{args.version}"
    subprocess.run(["docker", "pull", "--platform", "linux/arm64", source], check=True)
    image, os_name, arch = subprocess.check_output(
        ["docker", "image", "inspect", "--format", "{{.Id}} {{.Os}} {{.Architecture}}", source], text=True
    ).split()
    if (os_name, arch) != ("linux", "arm64"):
        raise RuntimeError("Expected a Linux ARM64 image")
    version = subprocess.check_output(
        ["docker", "run", "--rm", "--network", "none", "--platform", "linux/arm64", source, "postgres", "--version"],
        text=True,
    )
    if not re.match(rf"^postgres \(PostgreSQL\) {re.escape(args.version)}(?:\s|$)", version):
        raise RuntimeError("The pinned image does not contain the requested PostgreSQL version")
    subprocess.run(["docker", "tag", image, tag], check=True)
    archive = args.output / f"wherehouse-postgresql-{args.version}.tar"
    subprocess.run(["docker", "save", "--output", str(archive), tag], check=True)
    with archive.open("rb") as source_file:
        digest = hashlib.file_digest(source_file, "sha256").hexdigest()
    archive = archive.rename(args.output / f"wherehouse-postgresql-{args.version}-{digest}.tar")
    manifest = args.output / "postgresql.json"
    manifest.write_text(json.dumps({
        "format": "wherehouse-postgresql-v1",
        "architecture": arch,
        "minimumVersion": args.minimum_version,
        "version": args.version,
        "imageId": image,
        "sourceDigest": args.digest,
        "size": archive.stat().st_size,
        "sha256": digest,
    }, indent=2) + "\n")
    signature = manifest.with_suffix(".json.sig")
    subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(args.signing_key),
                    "-out", str(signature), str(manifest)], check=True)
    subprocess.run(["openssl", "dgst", "-sha256", "-verify", str(args.public_key),
                    "-signature", str(signature), str(manifest)], check=True)


if __name__ == "__main__":
    main()
