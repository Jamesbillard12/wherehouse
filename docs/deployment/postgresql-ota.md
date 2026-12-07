# PostgreSQL security updates

On an OTA-enabled appliance, sign in as an instance owner and open **Settings → System → PostgreSQL updates**. Select **Check for updates**, then select the offered PostgreSQL version and confirm installation. After the application OTA that introduces this feature, the Pi may need one restart to load the new host controller. The card identifies that state.

The first package upgrades installations running PostgreSQL 17.11 to 17.12. The controller verifies the publisher signature, package checksum, and ARM64 image identity before downtime. It then stops API writes, creates a full local backup using the existing backup destination, and reads it back to verify it. The browser may disconnect while API writes are paused. The controller keeps working and the card resumes checking once the API is reachable.

The replacement PostgreSQL image uses the existing data directory. The host records the previous image and installed schema on disk before it changes the running services. The update checks the running PostgreSQL version, the web and API health endpoints, and the database-backed API schema. A failed installation or an interrupted switch restores the previous image and verifies it against the same data. A failed recovery blocks other lifecycle changes until recovery passes. The backup remains available for the [restore procedure](backup-and-restore.md).

This workflow covers PostgreSQL 17 minor versions. PostgreSQL major upgrades and Raspberry Pi OS package updates have separate maintenance requirements. The [PostgreSQL 17.12 release notes](https://www.postgresql.org/docs/17/release-17-12.html) describe index types that may need reindexing. The standard WhereHouse schema declares no affected `bpchar`, GIN, or `gist_trgm_ops` indexes. Review any custom database extensions and indexes before approving the release for those installations.

## Package and publish

1. Dispatch **Package appliance PostgreSQL update** from `main` with the lowest supported version, the new PostgreSQL 17 minor version, and the immutable Docker Official Image digest for its Bookworm image. Use the protected `appliance-release` environment and the appliance release signing key pair.
2. Run with **publish** off to obtain a signed ARM64 candidate. For a test appliance, host `postgresql.json`, `postgresql.json.sig`, and the versioned tar together at an HTTPS location. Set `WHEREHOUSE_POSTGRES_MANIFEST_URL` in the test appliance's `config/appliance.env` to the candidate manifest URL. The appliance must already trust the signing key and have application OTA enabled.
3. Complete the physical checks below. Dispatch the same inputs with **publish** on after approval. The workflow publishes the tar and signed manifest to the `postgresql-stable` GitHub prerelease. Application OTA continues using its existing release feed. Keep the minimum version at the oldest source validated for that package so appliances can catch up after skipping a release.

During publication, a check may encounter an incomplete manifest/signature pair and fail verification. A subsequent check can pick up the finished pair. Versioned package archives are immutable. The PostgreSQL image selection is stored as a local Docker tag and survives reboot. The application OTA bundle does not contain or replace that tag.

## Physical acceptance

- [ ] On a Pi 4 or Pi 5 with PostgreSQL 17.11, install via Settings and confirm that 17.12 appears with a verified local backup.
- [ ] Check inventory, media, and an inventory edit after installation. Reboot and confirm the version and data persist.
- [ ] On a disposable appliance, exercise a candidate startup failure and confirm recovery to 17.11 with the same inventory. Interrupt an install during the restart and confirm the controller repairs it at boot.
- [ ] Repeat with external primary storage and verify that disconnecting the configured drive prevents maintenance.
- [ ] Apply a subsequent application OTA and confirm PostgreSQL remains at its installed version.
