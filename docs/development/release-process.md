# Release process

The first MVP tag is allowed only after the [execution plan](../product/mvp-execution-plan.md) exit
criteria and [release checklist](../product/mvp-release-checklist.md) are satisfied. Validate fresh
install, upgrade/migrations, primary workflow, physical devices, offline/realtime, restart/reboot,
backup/restore, realistic inventory, errors and documentation. Stabilization fixes release blockers;
it does not add speculative scope.

Application OTA releases use [`./build-release.sh`](../../build-release.sh) and the signed artifact
process in [Application OTA operations](../deployment/application-ota.md). They do not require or imply
a new Raspberry Pi OS image. Never store the release private key in this repository or an appliance.
Open **Actions → Publish appliance application release → Run workflow** on `main`. Choose a
patch, minor, or major bump, and select **Include Raspberry Pi 4 and Pi 5 images** when the
release needs fresh appliance images. Enable **Publish to the stable OTA feed** for a production
release. The default is an Actions-only rehearsal, which uses a temporary OTA signing key and
creates neither a tag nor a GitHub Release. The optional Pi images in a rehearsal use
the production OTA verification key.

The workflow pins the selected source commit across OTA, printer-discovery smoke tests, and the
optional image builds. It uses the protected `appliance-release` environment and native hosted
ARM64 runners for the builds. A separate human approval requires a reviewer configured on that
GitHub environment. The workflow checks the manifest signature, asset checksums and image metadata
before publishing a GitHub draft, then verifies that the stable OTA endpoint serves that manifest
and signature. A signed application-only release can also be triggered by pushing a `vX.Y.Z` tag on
`main`, or by selecting an existing tag in the workflow to resume an unpublished release. Rerun
only the failed publication job after a partial upload so it can reuse the original build artifacts.
Publication rejects mismatched existing assets.

The Git tag,
manifest version, API runtime version, web bundle version, image tags, appliance version marker, and
UI-reported installed version all derive from the same `X.Y.Z`.
