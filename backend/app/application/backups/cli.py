from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import re
import sys
import tempfile
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import select
from sqlalchemy.engine import make_url

from app.application.backups.artifact import create_artifact, verify_artifact
from app.application.backups.errors import BackupError
from app.application.backups.media import SelectedMediaRepository
from app.application.backups.models import ARTIFACT_SUFFIX, SCHEDULED_BACKUP_PREFIX
from app.application.backups.restore import RestoreReceipts
from app.application.backups.service import BackupService, read_manifest
from app.application.system.status import ensure_operation_space
from app.core.config import get_settings
from app.db.session import AsyncSessionFactory
from app.infrastructure.backups import DropboxBackupProvider, LocalBackupProvider, PostgresBackup
from app.infrastructure.backups.dropbox_credentials import DropboxCredentialStore
from app.infrastructure.backups.local_config import LocalDestinationStore
from app.models.core import Container, Item, Workspace
from app.services.image_storage import LocalImageStorage, get_image_storage

logger = logging.getLogger("wherehouse.backup")


async def canonical_media_keys() -> list[str]:
    async with AsyncSessionFactory() as session:
        item_paths = (
            await session.scalars(select(Item.image_path).where(Item.image_path.is_not(None)))
        ).all()
        container_paths = (
            await session.scalars(
                select(Container.image_path).where(Container.image_path.is_not(None))
            )
        ).all()
    return sorted({path for path in [*item_paths, *container_paths] if path})


async def workspace_identities() -> list[dict[str, str]]:
    async with AsyncSessionFactory() as session:
        workspaces = list(await session.scalars(select(Workspace).order_by(Workspace.id)))
    return [
        {"id": str(workspace.id), "type": workspace.workspace_type.value}
        for workspace in workspaces
    ]


async def backup_metadata() -> tuple[list[str], list[dict[str, str]]]:
    return await canonical_media_keys(), await workspace_identities()


def application_version() -> str:
    configured = os.environ.get("WHEREHOUSE_VERSION") or os.environ.get("APPLIANCE_IMAGE_VERSION")
    if configured:
        return configured
    try:
        return version("wherehouse-api")
    except PackageNotFoundError:
        return "development"


def schema_revision() -> str:
    config = Config(str(Path(__file__).parents[3] / "alembic.ini"))
    config.set_main_option("script_location", str(Path(__file__).parents[3] / "alembic"))
    heads = ScriptDirectory.from_config(config).get_heads()
    if len(heads) != 1:
        raise BackupError("Backup requires exactly one Alembic schema head")
    return heads[0]


def provider_from_settings(name: str):
    settings = get_settings()
    if name == "local":
        configured = LocalDestinationStore(settings.backup_local_config_file).load()
        return LocalBackupProvider.from_config(configured, settings.backup_local_dir)
    if name == "dropbox":
        refresh_token = DropboxCredentialStore(settings.dropbox_credential_file).load()
        return DropboxBackupProvider(
            app_key=settings.dropbox_app_key or "",
            app_secret=settings.dropbox_app_secret,
            refresh_token=refresh_token or settings.dropbox_refresh_token or "",
            folder=settings.dropbox_backup_folder,
        )
    raise BackupError(f"Unsupported backup provider: {name}")


def create_snapshot(settings, *, scheduled: bool = False) -> Path:
    ensure_operation_space(Path(settings.backup_staging_dir), 512 * 1024 * 1024)
    keys, workspace_metadata = asyncio.run(backup_metadata())
    media = SelectedMediaRepository(get_image_storage(), keys)
    database = PostgresBackup(settings.database_url)
    artifact = create_artifact(
        Path(settings.backup_staging_dir),
        database,
        media,
        schema_revision(),
        application_version(),
        workspace_metadata,
        scheduled=scheduled,
    )
    if settings.storage_management_enabled:
        RestoreReceipts(Path(settings.appliance_data_dir) / "config").record(artifact, database.database_size())
    return artifact


def prune_verified_backups(service: BackupService, key: str, ledger: Path, *, keep_last: int = 7) -> None:
    keys = set(json.loads(ledger.read_text())) if ledger.exists() else set()
    keys.add(key)

    def save() -> None:
        ledger.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", dir=ledger.parent, delete=False) as staged:
            temporary = Path(staged.name)
            try:
                json.dump(sorted(keys), staged)
                staged.flush()
                os.fsync(staged.fileno())
                os.replace(temporary, ledger)
            finally:
                temporary.unlink(missing_ok=True)

    # Later runs only count files that we know a previous run verified.
    save()
    service.prune_scheduled(key, keys, keep_last=keep_last)
    keys.intersection_update(item.key for item in service.list())
    save()


def publish_scheduled_backup(artifact: Path, destinations: list[str], config_directory: Path, *, keep_last: int = 7) -> dict:
    results = {}
    for destination in destinations:
        try:
            service = BackupService(provider_from_settings(destination))
            stored = service.store_scheduled(artifact)
        except (BackupError, OSError):
            results[destination] = {"verified": False, "message": "Could not store and verify the scheduled backup."}
            continue
        results[destination] = {"verified": True, "message": None}
        try:
            prune_verified_backups(service, stored.key, config_directory / f"scheduled-backups-{destination}.json",
                                   keep_last=keep_last)
        except (BackupError, OSError, ValueError, TypeError):
            results[destination]["message"] = "Backup verified. Could not remove older scheduled backups."

    # Keep the newest staged archive for recovery when any destination fails.
    for staged in artifact.parent.glob(f"{SCHEDULED_BACKUP_PREFIX}*{ARTIFACT_SUFFIX}"):
        if staged != artifact or all(result["verified"] for result in results.values()):
            try:
                staged.unlink()
            except OSError:
                logger.warning("Could not remove a scheduled backup staging file")
    return results


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description="WhereHouse backup administration")
    commands = result.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create", help="create, verify, and store a backup")
    create.add_argument("--provider", choices=("local", "dropbox"), default=None)
    create.add_argument("--verify-stored", action="store_true", help="read back and verify the stored backup")
    commands.add_parser("scheduled-snapshot", help="stage a scheduled snapshot")
    scheduled = commands.add_parser("scheduled-publish", help="store and verify a scheduled snapshot")
    scheduled.add_argument("key")
    scheduled.add_argument("destinations", choices=("local", "dropbox"), nargs="+")
    scheduled.add_argument("--keep", type=int, default=7)
    verify = commands.add_parser("verify", help="verify an artifact without restoring it")
    verify.add_argument("artifact", type=Path)
    inspect = commands.add_parser("inspect", help="print a verified artifact manifest")
    inspect.add_argument("artifact", type=Path)
    list_command = commands.add_parser("list", help="list stored backups")
    list_command.add_argument("--provider", choices=("local", "dropbox"), default=None)
    retrieve = commands.add_parser("retrieve", help="retrieve and verify a stored backup")
    retrieve.add_argument("key")
    retrieve.add_argument("destination", type=Path)
    retrieve.add_argument("--provider", choices=("local", "dropbox"), default=None)
    delete = commands.add_parser("delete", help="delete a stored backup")
    delete.add_argument("key")
    delete.add_argument("--provider", choices=("local", "dropbox"), default=None)
    prune = commands.add_parser("prune", help="retain only the newest backups")
    prune.add_argument("--keep", type=int, default=None)
    prune.add_argument("--provider", choices=("local", "dropbox"), default=None)
    restore = commands.add_parser("restore", help="restore into an empty database")
    restore.add_argument("artifact", type=Path)
    restore.add_argument("--confirm", required=True, metavar="RESTORE_BACKUP_ID")
    stage = commands.add_parser("stage-restore", help="prepare an appliance restore candidate")
    stage.add_argument("operation_id")
    stage.add_argument("provider", choices=("local", "dropbox"))
    stage.add_argument("key")
    commands.add_parser("destinations", help="show configured destinations and health")
    configure = commands.add_parser("configure-local", help="configure local or mounted storage")
    configure.add_argument("path", type=Path)
    configure.add_argument("--label", default="External storage")
    return result


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args = parser().parse_args(argv)
    settings = get_settings()
    try:
        if args.command == "configure-local":
            configured = LocalDestinationStore(settings.backup_local_config_file).save(
                args.path, args.label
            )
            free = LocalDestinationStore.validate(configured.path)
            print(
                json.dumps(
                    {
                        "provider": "local",
                        "label": configured.label,
                        "path": str(configured.path),
                        "healthy": True,
                        "free_bytes": free,
                    }
                )
            )
            return 0
        if args.command == "destinations":
            configured = LocalDestinationStore(settings.backup_local_config_file).load()
            local_path = (
                configured.path
                if configured
                else Path(settings.backup_local_dir).expanduser().resolve()
            )
            try:
                free = LocalBackupProvider.from_config(configured, settings.backup_local_dir).require_capacity().free_bytes
                local = {"healthy": True, "free_bytes": free}
            except (BackupError, OSError) as error:
                local = {"healthy": False, "error": str(error)}
            print(
                json.dumps(
                    {
                        "local": {
                            "label": configured.label if configured else "External storage",
                            "path": str(local_path),
                            **local,
                        },
                        "dropbox": {
                            "configured": bool(
                                settings.dropbox_app_key
                                and (
                                    DropboxCredentialStore(settings.dropbox_credential_file).load()
                                    or settings.dropbox_refresh_token
                                )
                            )
                        },
                    },
                    indent=2,
                )
            )
            return 0
        if args.command == "verify":
            print(verify_artifact(args.artifact))
            return 0
        if args.command == "inspect":
            print(json.dumps(read_manifest(args.artifact), indent=2, sort_keys=True))
            return 0
        if args.command == "stage-restore":
            if not settings.storage_management_enabled or not re.fullmatch(r"[0-9a-f]{32}", args.operation_id):
                raise BackupError("Invalid appliance restore operation")
            work = Path(settings.appliance_data_dir) / "restore-work" / args.operation_id
            revision = schema_revision()
            receipt = RestoreReceipts(Path(settings.appliance_data_dir) / "config")
            archive = work / "snapshot.whbackup"
            try:
                backup_id = receipt.retrieve(provider_from_settings(args.provider), args.key, archive, revision)
                if verify_artifact(archive).backup_id != backup_id:
                    raise BackupError("The archive does not match the selected backup")
                url = make_url(settings.database_url).set(database=f"wherehouse_restore_{args.operation_id}")
                storage = LocalImageStorage(str(work / "candidate-media"))
                media = SelectedMediaRepository(storage, [])
                if any(storage.root.iterdir()):
                    raise BackupError("Restore staging media must be empty")
                BackupService.restore(
                    archive, PostgresBackup(url.render_as_string(hide_password=False)), media,
                    revision, confirmed=True, scratch=work,
                )
            finally:
                archive.unlink(missing_ok=True)
            return 0
        if args.command == "restore":
            verified = verify_artifact(args.artifact)
            if args.confirm != verified.backup_id:
                raise BackupError(f"Confirmation must exactly match backup ID {verified.backup_id}")
            storage = get_image_storage()
            if storage.list_keys():
                raise BackupError("Restore media destination is not empty; use a clean environment")
            media = SelectedMediaRepository(storage, [])
            scratch = Path(settings.backup_staging_dir)
            scratch.mkdir(parents=True, exist_ok=True)
            logger.info("restore started backup_id=%s", verified.backup_id)
            restored = BackupService.restore(
                args.artifact,
                PostgresBackup(settings.database_url),
                media,
                schema_revision(),
                confirmed=True,
                scratch=scratch,
            )
            logger.info("restore completed backup_id=%s", restored.backup_id)
            return 0

        if args.command == "scheduled-snapshot":
            print(json.dumps({"key": create_snapshot(settings, scheduled=True).name}))
            return 0
        if args.command == "scheduled-publish":
            if (
                Path(args.key).name != args.key
                or not args.key.startswith(SCHEDULED_BACKUP_PREFIX)
                or not args.key.endswith(ARTIFACT_SUFFIX)
            ):
                raise BackupError("Invalid scheduled backup key")
            if not 1 <= args.keep <= 30:
                raise BackupError("Scheduled retention must be between 1 and 30 backups")
            artifact = Path(settings.backup_staging_dir) / args.key
            print(json.dumps(publish_scheduled_backup(
                artifact, list(dict.fromkeys(args.destinations)), Path(settings.appliance_data_dir) / "config",
                keep_last=args.keep,
            )))
            return 0

        provider_name = args.provider or settings.backup_provider
        service = BackupService(provider_from_settings(provider_name))
        if args.command == "create":
            logger.info("backup started provider=%s", provider_name)
            artifact = create_snapshot(settings)
            verified = verify_artifact(artifact)
            stored = service.store(artifact)
            if args.verify_stored:
                with tempfile.TemporaryDirectory(prefix="verify-", dir=settings.backup_staging_dir) as directory:
                    restored = service.retrieve(stored.key, Path(directory) / artifact.name)
                    if restored.backup_id != verified.backup_id:
                        raise BackupError("The backup destination returned a different archive")
            logger.info(
                "backup completed backup_id=%s provider=%s", verified.backup_id, provider_name
            )
            print(
                json.dumps(
                    {
                        "backup_id": verified.backup_id,
                        "local_artifact": str(artifact),
                        "key": stored.key,
                        "size": stored.size,
                    }
                )
            )
            return 0
        if args.command == "list":
            print(json.dumps([item.__dict__ for item in service.list()], default=str, indent=2))
        elif args.command == "retrieve":
            print(service.retrieve(args.key, args.destination))
        elif args.command == "delete":
            service.delete(args.key)
        elif args.command == "prune":
            print(json.dumps(service.prune(args.keep or settings.backup_retention_count)))
        return 0
    except (RuntimeError, ValueError, OSError) as error:
        logger.error("%s", error)
        return 1


if __name__ == "__main__":
    sys.exit(main())
