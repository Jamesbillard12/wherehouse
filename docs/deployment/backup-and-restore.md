# Backup and restore operations

WhereHouse provides an administrative CLI for a portable full-instance backup. Run commands from
`backend/` with the production environment loaded. PostgreSQL `pg_dump`, `pg_restore`, and `psql` are
required; the backend container includes PostgreSQL client tools.

Stop or quiesce API writes during `create` and keep the API stopped during restore. The PostgreSQL
dump is transactionally consistent; quiescing also keeps database media references stable while
canonical media is collected.

On the Pi appliance, `wherehouse-backup create [local|dropbox]` performs this quiescing around the
same CLI. Appliance updates invoke it before changing images or running migrations.

`BACKUP_STAGING_DIR` holds temporary snapshot files and finalized artifacts and defaults to
`./backup-staging`. Allow room for the database dump, media, and archive on that filesystem.
Backup creation checks for 512 MiB of free space in addition to upcoming media and archive writes.
Clean CLI restores also use this staging filesystem. They check for room to extract the archive
plus 512 MiB before importing PostgreSQL. Allow additional space on the database and media
destinations for the restored data. Provider storage follows verification. The local artifact
remains if upload or copy fails. Successful staging artifacts remain until the operator removes
them under normal storage policy. Monitor this directory's disk use.

## Local disk or mounted external SSD

Create and mount the destination first, then save it with the server-side admin CLI. WhereHouse
registers it with a hidden, private identity marker. If the drive disappears or another drive takes
its place, WhereHouse refuses operations against the configured destination, even when the mount
directory still exists. Reconnect the original drive to resume.

```bash
python -m app.application.backups.cli configure-local /mnt/wherehouse-backups \
  --label "Backup SSD"
python -m app.application.backups.cli destinations
python -m app.application.backups.cli create --provider local
python -m app.application.backups.cli list --provider local
python -m app.application.backups.cli retrieve <key.whbackup> /safe/copy.whbackup --provider local
python -m app.application.backups.cli verify /safe/copy.whbackup
python -m app.application.backups.cli inspect /safe/copy.whbackup
python -m app.application.backups.cli prune --provider local --keep 7
python -m app.application.backups.cli delete <key.whbackup> --provider local
```

The configuration is stored in `BACKUP_LOCAL_CONFIG_FILE` (default
`./.data/local-backup-destination.json`) with mode `0600`. `BACKUP_LOCAL_DIR` remains a deployment
environment fallback when no saved configuration exists. The `destinations` command reports the raw
path, mount/write health, and available bytes to the server administrator; authenticated client status
receives the friendly label, health state, and used, available, and total bytes for the
configured backup filesystem.

If an older saved destination has no identity marker, mount the intended drive and run
`configure-local` again with its existing path and label. This registers the destination and
preserves existing archives. Environment-only local paths continue to use their host-managed mount
configuration.

Writes use a hidden `.incomplete` sibling, check available bytes, flush/fsync, and atomically rename.
Missing mounts, insufficient space, permission errors, disconnect/write failures, and missing objects
fail without advertising an incomplete artifact.

## Dropbox App Folder

The appliance publisher configures the public app key for a scoped Dropbox **App folder** app.
Grant the app `files.metadata.read`, `files.content.read`, and `files.content.write`. Published
builds use the `WHEREHOUSE_DROPBOX_APP_KEY` GitHub Actions variable for both signed application
releases and appliance images. A self-hosted deployment can set `DROPBOX_APP_KEY` directly.

In **Settings → Backup & Restore**, an instance owner selects **Connect Dropbox**, approves
access in the Dropbox tab, and pastes the one-time code into WhereHouse. The default flow uses
PKCE and offline authorization without a redirect address. Existing deployments can still set
`DROPBOX_REDIRECT_URI` to their registered callback. The refresh token stays in the server-only
`DROPBOX_CREDENTIAL_FILE` with mode `0600`. An optional `DROPBOX_APP_SECRET` or pre-provisioned
`DROPBOX_REFRESH_TOKEN` remains a deployment secret. Web disconnect cannot remove an
environment-owned token. `DROPBOX_BACKUP_FOLDER` defaults to `/WhereHouse/Backups`.

Use the same commands with `--provider dropbox`. Each operation exchanges the refresh token for a
short-lived access token. Uploads at most 150 MiB use the single-call API; larger artifacts use an
8 MiB upload session. Retrieval is finalized locally only after the response completes, then the
same core verifier and restore flow used by local backups runs. Authorization, path, rate-limit,
quota, timeout/network, missing-object, and malformed-response failures become concise admin errors;
tokens are never logged.

The authenticated `GET /api/v1/backups/status` response is instance-scoped and reports Dropbox plus
friendly local/external-storage health without exposing absolute paths. Web can connect, reauthorize,
disconnect, and run Dropbox backup. Mobile presents status and last success only. Local destination
configuration and raw-path health remain CLI-only.

The web **Back up now** action verifies a readback from Dropbox before reporting success. Keep enough
primary storage for the snapshot and a verification copy. **Backup history** lists recent stored
files by destination. For restore eligibility, use the separate restore workflow.

## Scheduled backups

In **Settings → Backup & Restore → Backup schedule**, an appliance owner can choose Daily,
Weekly, or Off, and enable local storage and Dropbox separately. The schedule starts off.
The selected time follows the time zone shown in the form. The Pi runs the schedule with
the browser closed and catches up once after a missed run when the app and primary storage are
available.

WhereHouse pauses API writes while capturing a consistent snapshot, then starts the app again
before storing and verifying the archive. Owners can choose to retain 1–30 verified scheduled
backups per destination. The default is seven. Older verified copies are removed after verifying a
new scheduled backup. Manual and pre-update backups are kept. The page reports the next run,
last successful backups, and any errors. Connecting or changing Dropbox requires explicit approval
of scheduled uploads for that connection. Manual backups remain available between scheduled runs.

Scheduled backups need the updated appliance controller. A staged controller becomes active
when its host service next starts.

## Restore from Settings on an existing Pi

1. Sign in as an instance owner and open **Settings → Backup & Restore → Restore from backup**.
2. Choose **Local storage** or the connected **Dropbox** account, then select a backup by its date and time.
3. Review the restore scope, type `RESTORE BACKUP`, and select **Restore backup**.
4. When WhereHouse returns, sign in with an account from the backup. Verify your households,
   inventory, QR identifiers, and images. Pair devices again if needed.

The restore replaces data and images for the entire appliance. Changes made after the selected
snapshot disappear from the active app. The Pi keeps its appliance configuration, including
primary storage and Dropbox credentials.

The backup must have been created on this appliance after installing the in-app restore update,
and its schema must match the installed app. WhereHouse checks the archive against a digest saved
separately at backup creation. Create a new backup to get an in-app restore point. Use the clean
restore procedure below for older archives and migration to another Pi.

The controller restores to a separate database and media directory while the current app remains
available. It briefly stops the app to switch both together. If activation fails or the Pi
restarts during the switch, the controller switches back to the previous database and media.
After a successful restore, the previous database and images are kept for administrator recovery.
These copies use primary storage. The recovery journal at `config/backup-restore.json` records
the last operation and its previous database. The corresponding directory
`restore-work/<operation-id>/previous-media` contains the previous images after successful
activation. Keep these until an administrator has verified the restored app and reviewed retention.

In-app restore needs the updated appliance controller as well as the updated web and API
images. A staged controller becomes active when its host service next starts.

## Clean restore

Create a brand-new empty PostgreSQL database and an empty media destination, configure the new
WhereHouse environment, and keep its API stopped. Retrieve the artifact if needed, then:

```bash
python -m app.application.backups.cli verify /safe/backup.whbackup
python -m app.application.backups.cli inspect /safe/backup.whbackup
python -m app.application.backups.cli restore /safe/backup.whbackup --confirm <exact-backup-id>
```

Restore refuses non-empty targets, an incorrect confirmation ID, corrupt/incomplete archives,
unsupported format versions, and a schema revision different from the running code. Start the API
only after restore succeeds and validate household/login, hierarchy, items/quantities/placements,
identifiers, and every intended image. If database restore fails, its single transaction rolls back.
If a media write fails after database commit, discard/recreate both clean targets and retry.

New artifacts enumerate every workspace UUID and type in the manifest. The full-instance restore keeps
those stable IDs, memberships, and workspace-scoped resources together; it does not merge one workspace
into an existing instance. Pre-workspace format-v1 artifacts remain verifiable, but their older Alembic
revision prevents restoring them directly into the workspace schema.

Secrets and active session/device credentials are not restored. Re-enter environment secrets, sign
in again, re-pair mobile clients, resync their caches, and review old queued mutations. The administrator CLI requires a clean target and the matching schema. Version 1 archives are unencrypted.
Run a periodic clean-environment drill; successful creation or upload alone is not recovery evidence.
