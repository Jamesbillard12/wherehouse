# NAS storage and disaster recovery hardening

Tracked in [WhereHouse #76](https://trello.com/c/kqid4PqN). The appliance uses the Python API and a
root-owned `wherehouse-ops` controller on an allowlisted Unix socket. Continue to use the existing
controller, backup providers, signed OTA and Settings surfaces.

## Gap analysis and implementation order

| Priority | Existing capability | Gap and next increment |
| --- | --- | --- |
| P0 | UUID-backed ext4 external primary, separate application and share roots, verified migration | Validate the actual application bind mount before reporting capacity or storage readiness. Show actionable pressure and SMB availability in Settings. Verify reboot, unplug, wrong-drive and reconnect behavior on disposable hardware. |
| P0 | Isolated, authenticated `Shared` Samba export | Prove kernel-enforced ext4 project quotas on disposable media. Measure allocated blocks and inodes, test inheritance and concurrent SMB writes, and verify persistence before exposing owner-managed quota settings. |
| P0 | Local and Dropbox backups, scheduled verification, in-place restore with rollback | Distinguish same-filesystem copies from independent recovery. Validate the current portable format on clean PostgreSQL and fresh media, then design a browser recovery path for a replacement appliance. |
| P1 | Settings shows last successful backups, schedule and restore progress | Add backup history, owner retention controls and destination-specific warnings. Design opt-in NAS-content and appliance-configuration recovery with a separate secret-handling policy. |

A NAS hard quota must leave measured headroom for the application and database, including inode
availability. A share quota alone cannot prevent backup staging from filling the drive. Bound
staging and retained recovery copies separately, and test with both file-heavy and byte-heavy
workloads. Use the quota counters for share usage once available so polling does not traverse the NAS
tree. A quota reduction below existing usage must preserve files and let the owner free space.
Legacy ext4 volumes need an explicit capability check and a verified backup before any offline
conversion. Treat project-quota support and enforcement as conditions to verify on the published Pi
kernel and tools. [ext4 feature documentation](https://www.kernel.org/doc/html/v5.0/filesystems/ext4/globals.html)
and [tune2fs](https://man7.org/linux/man-pages/man8/tune2fs.8.html) describe the relevant filesystem features.

## Shared folder quota

Newly prepared external primary drives enable ext4 project quotas. The appliance applies an initial
byte and inode hard limit when enabling `Shared` on a quota-capable drive. Samba checks that the
limits are active on startup. An instance owner can change the byte limit in **Settings → Network
Storage → Shared folder quota**. The screen shows allocated space and inode use from the kernel.
The initial limit and increases leave at least 2 GiB or 10% of filesystem capacity, whichever is
greater, available for other storage at configuration time. Limits continue to apply during concurrent
writes. If a lower limit is below current usage, existing files remain readable and space must be freed
before more can be written. Other uses of the disk, including backups and media, still consume space.

Existing primary drives prepared without project quotas keep their format and SMB configuration.
Settings warns when the share has no enforced quota. Moving those files to quota-capable storage and
validating an in-place conversion path are separate operations.

## Validation completed

- A local synthetic backup restored into a separate, empty PostgreSQL 17.12 instance via the
  existing CLI in an ARM64 container. The archive was stored in and retrieved from a registered
  local destination. Workspace and owner membership, inventory quantity, QR ID and image contents
  matched. The session credential was excluded, and a second restore into the populated target was
  refused.
- Automated tests simulate a full staging filesystem, a quota error during snapshot creation, and
  insufficient capacity for expanded restore contents. Backup failures clean up partial files and
  restore preflight runs before writing to the target database or media store.
- The Pi 4's ARM64 kernel enforced block and inode limits on a scratch ext4 filesystem created in
  RAM. The production quota routine was also verified on a separate RAM-backed filesystem through
  setting, concurrent writes, space recovery and remount. The app, its real USB drive and Samba
  configuration were left alone.

## Independent recovery copies

A backup stored on the primary drive can recover a logical change but may disappear with that drive.
Settings warns when a local backup shares the application filesystem. Two filesystems can still be
partitions on the same physical disk.
Explicitly registered local backup destinations verify their on-volume identity for listing,
writing, retrieving, and pruning archives. Older registrations need to be saved again with the
intended drive mounted to establish that identity.
Keep an independent copy on Dropbox or a physically separate backup disk. For a replacement appliance,
use the [clean restore procedure](backup-and-restore.md#clean-restore). Current portable artifacts
exclude secrets and SMB files. The Settings restore on an existing Pi uses locally recorded receipts.
For browser recovery after the primary disk and receipt are lost, establish a trust anchor that
survives independently of the failed disk. Keep the existing same-appliance restore receipt check.
Validate a replacement against a clean database and media target before activating it. Any optional
appliance configuration or SMB archive needs its own versioned scope and must exclude reusable
credentials by default.

## Physical validation checklist

Use spare Pi 4 and Pi 5 appliances and disposable storage. Obtain explicit approval before any
destructive action on existing live storage.

- [ ] Boot on the correct external drive. Verify the reported bind and capacity, and that the app and SMB
      start after reboot.
- [ ] Unplug disposable primary storage and try a different drive. Verify a clear unavailable state,
      no fallback data or share, and recovery on reconnecting the original drive.
- [ ] Apply a small test quota. Run parallel SMB writes, exhaust quota and inode allowances, and verify
      inventory edits and PostgreSQL transactions still work.
- [ ] Free space and reboot. Verify quota usage and enforcement recover without changes to files or credentials.
- [ ] Exercise interrupted backups, corrupted artifacts, insufficient restore capacity, and activation
      rollback. Verify errors are actionable and the previous data remains readable.
- [ ] Use an independent local or Dropbox copy on a clean installation with a replacement drive.
      Verify logins, workspace and inventory IDs, QR identifiers, images, and expected re-pairing.
