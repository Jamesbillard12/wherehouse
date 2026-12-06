"""Resolve the version and immutable source commit for a hosted release."""

from __future__ import annotations

import argparse
import subprocess

from build_release import SEMVER, version_tuple


def git(*args: str) -> str:
    return subprocess.check_output(["git", *args], text=True).strip()


def bumped_version(tags: list[str], bump: str) -> str:
    versions = [
        version_tuple(tag[1:]) for tag in tags if tag.startswith("v") and SEMVER.fullmatch(tag[1:])
    ]
    major, minor, patch = max(versions, default=(0, 1, -1))
    match bump:
        case "patch":
            return f"{major}.{minor}.{patch + 1}"
        case "minor":
            return f"{major}.{minor + 1}.0"
        case "major":
            return f"{major + 1}.0.0"
        case _:
            raise ValueError(f"Unsupported version bump {bump}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tag")
    parser.add_argument("--bump", choices=("patch", "minor", "major"), default="patch")
    parser.add_argument("--require-main", action="store_true")
    args = parser.parse_args()

    if args.tag:
        if not args.tag.startswith("v"):
            parser.error("An existing release tag must start with v")
        version_tuple(args.tag[1:])
        tag = args.tag
        ref = f"refs/tags/{tag}^{{commit}}"
    else:
        tag = f"v{bumped_version(git('tag', '--list', 'v*').splitlines(), args.bump)}"
        ref = "HEAD"
    source = git("rev-parse", "--verify", ref)
    if args.require_main:
        result = subprocess.run(
            ["git", "merge-base", "--is-ancestor", source, "refs/remotes/origin/main"],
            check=False,
        )
        if result.returncode != 0:
            parser.error("The release commit must be on origin/main")
    print(f"tag={tag}")
    print(f"version={tag[1:]}")
    print(f"source={source}")


if __name__ == "__main__":
    main()
