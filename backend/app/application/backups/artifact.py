from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import zipfile
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any, BinaryIO
from uuid import uuid4

from app.application.backups.capacity import report_capacity_errors, require_workspace_space
from app.application.backups.errors import BackupCompatibilityError, BackupIntegrityError
from app.application.backups.models import (
    ARTIFACT_SUFFIX,
    BACKUP_FORMAT_VERSION,
    SCHEDULED_BACKUP_PREFIX,
    VerifiedBackup,
)
from app.application.backups.ports import DatabaseBackup, MediaRepository

MANIFEST_NAME = "manifest.json"
CHECKSUMS_NAME = "checksums.json"
DATABASE_NAME = "database/postgres.dump"


def _sha256_stream(handle: BinaryIO) -> str:
    digest = hashlib.sha256()
    for chunk in iter(lambda: handle.read(1024 * 1024), b""):
        digest.update(chunk)
    return digest.hexdigest()


def sha256_file(path: Path) -> str:
    with path.open("rb") as handle:
        return _sha256_stream(handle)


def _safe_member(name: str) -> bool:
    path = PurePosixPath(name)
    return bool(name) and not path.is_absolute() and ".." not in path.parts


def create_artifact(
    destination_dir: Path,
    database: DatabaseBackup,
    media: MediaRepository,
    schema_revision: str,
    app_version: str,
    workspaces: list[dict[str, str]] | None = None,
    *,
    scheduled: bool = False,
) -> Path:
    operation = "Backup creation"
    with report_capacity_errors(operation):
        destination_dir.mkdir(parents=True, exist_ok=True)
    require_workspace_space(destination_dir, operation)
    backup_id = str(uuid4())
    created_at = datetime.now(UTC)
    prefix = SCHEDULED_BACKUP_PREFIX if scheduled else "wherehouse-"
    name = f"{prefix}{created_at:%Y%m%dT%H%M%SZ}-{backup_id[:8]}{ARTIFACT_SUFFIX}"
    final_path = destination_dir / name
    temporary_path = destination_dir / f".{name}.incomplete"

    with (
        report_capacity_errors(operation),
        tempfile.TemporaryDirectory(prefix=".wherehouse-backup-", dir=destination_dir) as raw_workspace,
    ):
        workspace = Path(raw_workspace)
        database_path = workspace / DATABASE_NAME
        database_path.parent.mkdir(parents=True)
        database.create_snapshot(database_path)
        require_workspace_space(workspace, operation)

        media_entries: list[dict[str, Any]] = []
        for key in media.list_keys():
            if not _safe_member(key):
                raise BackupIntegrityError(f"Unsafe media key: {key}")
            stored = media.get(key)
            if stored is None:
                raise BackupIntegrityError(f"Referenced media disappeared during backup: {key}")
            require_workspace_space(workspace, operation, len(stored.content))
            media_path = workspace / "media" / key
            media_path.parent.mkdir(parents=True, exist_ok=True)
            media_path.write_bytes(stored.content)
            media_entries.append({"key": key, "content_type": stored.content_type})

        manifest = {
            "format": "wherehouse-portable-backup",
            "format_version": BACKUP_FORMAT_VERSION,
            "backup_id": backup_id,
            "created_at": created_at.isoformat(),
            "application_version": app_version,
            "schema_revision": schema_revision,
            "scope": "full-instance",
            "workspaces": workspaces or [],
            "database": {"path": DATABASE_NAME, "format": "postgresql-custom"},
            "media": media_entries,
            "excluded": ["user_sessions", "pairing_sessions", "devices", "runtime_secrets"],
            "encryption": {"enabled": False},
        }
        manifest_path = workspace / MANIFEST_NAME
        manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")

        content_paths = [database_path, manifest_path]
        content_paths.extend(workspace / "media" / item["key"] for item in media_entries)
        checksums = {
            path.relative_to(workspace).as_posix(): f"sha256:{sha256_file(path)}"
            for path in content_paths
        }
        (workspace / CHECKSUMS_NAME).write_text(
            json.dumps({"algorithm": "sha256", "files": checksums}, indent=2, sort_keys=True) + "\n"
        )

        try:
            with zipfile.ZipFile(temporary_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                for path in sorted(workspace.rglob("*")):
                    if path.is_file():
                        require_workspace_space(workspace, operation, path.stat().st_size)
                        archive.write(path, path.relative_to(workspace).as_posix())
            require_workspace_space(workspace, operation)
            os.replace(temporary_path, final_path)
        finally:
            temporary_path.unlink(missing_ok=True)
    return final_path


def verify_artifact(artifact: Path) -> VerifiedBackup:
    if not artifact.is_file():
        raise BackupIntegrityError(f"Backup artifact does not exist: {artifact}")
    try:
        with zipfile.ZipFile(artifact) as archive:
            names = archive.namelist()
            if any(not _safe_member(name) for name in names):
                raise BackupIntegrityError("Backup contains an unsafe path")
            if len(names) != len(set(names)):
                raise BackupIntegrityError("Backup contains duplicate paths")
            required = {MANIFEST_NAME, CHECKSUMS_NAME, DATABASE_NAME}
            if not required.issubset(names):
                raise BackupIntegrityError("Backup is missing required files")
            manifest = json.loads(archive.read(MANIFEST_NAME))
            checksums = json.loads(archive.read(CHECKSUMS_NAME))
            if manifest.get("format") != "wherehouse-portable-backup":
                raise BackupCompatibilityError("Not a WhereHouse backup")
            version = manifest.get("format_version")
            if version != BACKUP_FORMAT_VERSION:
                raise BackupCompatibilityError(
                    f"Unsupported backup format version {version}; supported: {BACKUP_FORMAT_VERSION}"
                )
            if checksums.get("algorithm") != "sha256":
                raise BackupCompatibilityError("Unsupported checksum algorithm")
            expected_files = checksums.get("files")
            if not isinstance(expected_files, dict):
                raise BackupIntegrityError("Malformed checksum index")
            for name, expected in expected_files.items():
                if (
                    name not in names
                    or not isinstance(expected, str)
                    or not expected.startswith("sha256:")
                ):
                    raise BackupIntegrityError(f"Missing or malformed checksum entry: {name}")
                with archive.open(name) as handle:
                    actual = _sha256_stream(handle)
                if actual != expected.removeprefix("sha256:"):
                    raise BackupIntegrityError(f"Checksum mismatch: {name}")
            declared = {DATABASE_NAME, MANIFEST_NAME}
            declared.update(f"media/{item['key']}" for item in manifest.get("media", []))
            if set(expected_files) != declared:
                raise BackupIntegrityError("Manifest and checksum index disagree")
            if set(names) != declared | {CHECKSUMS_NAME}:
                raise BackupIntegrityError("Backup contains undeclared files")
            created_at = datetime.fromisoformat(manifest["created_at"])
            # Pre-workspace format-v1 artifacts remain verifiable; their exact schema
            # revision still prevents an unsafe restore into the workspace schema.
            workspaces = manifest.get("workspaces", [])
            if not isinstance(workspaces, list) or any(
                not isinstance(workspace, dict)
                or not isinstance(workspace.get("id"), str)
                or not isinstance(workspace.get("type"), str)
                or not workspace["type"]
                for workspace in workspaces
            ):
                raise BackupIntegrityError("Backup workspace metadata is malformed")
            return VerifiedBackup(
                artifact=artifact,
                backup_id=manifest["backup_id"],
                created_at=created_at,
                schema_revision=manifest["schema_revision"],
                media_count=len(manifest.get("media", [])),
                encrypted=bool(manifest.get("encryption", {}).get("enabled")),
                workspaces=tuple(
                    (workspace["id"], workspace["type"]) for workspace in workspaces
                ),
            )
    except (zipfile.BadZipFile, json.JSONDecodeError, KeyError, ValueError, TypeError) as error:
        raise BackupIntegrityError(f"Malformed backup artifact: {error}") from error


def extract_verified(artifact: Path, destination: Path) -> dict[str, Any]:
    verify_artifact(artifact)
    operation = "Restore extraction"
    with report_capacity_errors(operation), zipfile.ZipFile(artifact) as archive:
        staging = next(parent for parent in destination.parents if parent.exists())
        members = archive.infolist()
        require_workspace_space(staging, operation, sum(member.file_size for member in members))
        destination.mkdir(parents=True, exist_ok=False)
        for member in members:
            if not _safe_member(member.filename):
                raise BackupIntegrityError("Backup contains an unsafe path")
            target = destination / member.filename
            target.parent.mkdir(parents=True, exist_ok=True)
            if not member.is_dir():
                with archive.open(member) as source, target.open("wb") as output:
                    shutil.copyfileobj(source, output)
    return json.loads((destination / MANIFEST_NAME).read_text())
