# Raspberry Pi deployment

The appliance build, first-boot, lifecycle, update, reset, storage, and recovery details live in
[`deploy/raspberry-pi/README.md`](../../deploy/raspberry-pi/README.md). They are an implementation
guide, not evidence of a physically validated appliance release.

The implementation uses model-specific Raspberry Pi OS Lite 64-bit images for Pi 4 and Pi 5, the
canonical Compose stack, embedded containers, unique first-boot state, systemd, and Avahi. Complete
the [physical validation checklist](../product/raspberry-pi-validation.md) before claiming support.

Apple Silicon macOS with Docker Desktop is the supported developer build path; the script supplies a
pinned privileged Linux ARM64 environment and does not require a physical Pi or host-installed Linux
image tools. Raspberry Pi Imager customization for a standalone local Trixie image remains unsupported
and unvalidated; use Ethernet for the first hardware exercise.

The builder host is stable Debian Bookworm even though the generated appliance is Raspberry Pi OS
Trixie. This separates a reproducible supported build environment from the target filesystem and
avoids Docker-layer APT-index loss.

## Application OTA

Application OTA is implemented separately from image/OS updating. Provision an image with a trusted
manifest URL and the matching release public key:

```sh
WHEREHOUSE_UPDATE_MODE=enabled \
WHEREHOUSE_UPDATE_MANIFEST_URL=https://github.com/Jamesbillard12/wherehouse/releases/latest/download/release.json \
WHEREHOUSE_UPDATE_PUBLIC_KEY_FILE=/secure/wherehouse-release-public.pem \
deploy/raspberry-pi/image/build-image.sh next pi4
```

The signing private key must never be put in the repository or appliance. Use
`WHEREHOUSE_UPDATE_MODE=disabled` for an intentionally offline image; enabled mode fails the build
unless both trust inputs are valid. The host `wherehouse-update.service` persists status
at `/var/lib/wherehouse/config/update-state.json` and exposes only a local Unix socket to the API.
Settings → System can check and install; the host operation continues while web/API containers restart.

See [Application OTA operations](application-ota.md) for building, publishing, recovery, and validation.

## Printer discovery

Pi images install CUPS with USB and DNS-SD backends. CUPS runs on the host, keeps its package
defaults for local listeners, and receives USB and mDNS events there. The API uses the root-only
`/run/wherehouse/printers.sock` in its existing runtime mount. The socket accepts no commands or
arguments. Its systemd service runs as `wherehouse-printers`, which can enumerate devices through
the CUPS Unix socket without printer-administration privileges. The API container receives no CUPS
socket or USB devices. Discovery failure does not affect application or standalone process health.

With an owner bearer credential, call `GET /api/v1/system/printers/discovery`. A successful
response contains `devices`, an array with the same fields as the standalone `/devices` response.
An empty array means the scan completed with no devices. HTTP 503 means discovery is unavailable,
and HTTP 504 means it timed out. Credentials paired to a workspace must have owner membership in that
workspace.

The scan uses [`lpinfo -l -v`](https://openprinting.github.io/cups/doc/man-lpinfo.html) to enumerate
available hardware reported by the CUPS backends. [`lpstat -v`](https://openprinting.github.io/cups/doc/man-lpstat.html)
lists configured queues and their device assignments. A queue can remain after the printer is
disconnected, and discovery does not probe print readiness. Network results depend on the printer
advertising its service and on multicast DNS reaching the Pi. An abrupt disconnect may remain
visible until its announcement expires.

CUPS stores queue records and local configuration under `/etc/cups` on the appliance root
filesystem. Reboot reuses that filesystem. Signed application OTA replaces application images and
can replace the updater executable. It leaves the CUPS packages, host discovery code, and
`/etc/cups` in place. Upgrading an older image through application OTA alone cannot enable
discovery. Reflashing replaces the root filesystem, and WhereHouse inventory backups do not
include CUPS configuration.

### Direct QR label printing

Use a Pi image that includes the label print service. Application OTA can ship the button and API
changes. Installing the print socket, PDF renderer, and IPP readiness tools requires the
corresponding appliance image.

Connect the QL-820NWB to the Pi's LAN and enable AirPrint on the printer. The Pi can use Ethernet
or Wi-Fi. From the Pi console or an existing owner-admin session, find the Brother's IPP endpoint
with `ippfind --print`. Create a CUPS queue named `wherehouse-labels` with the advertised
`ipp://` or `ipps://` URI. The label queue is separate from your system default printer.

```sh
sudo lpadmin -p wherehouse-labels -E -v '<BROTHER_IPP_URI>' -m everywhere -o printer-error-policy=abort-job
lpoptions -p wherehouse-labels -l
# Replace LABEL_MEDIA with the queue's option for the loaded roll.
sudo lpadmin -p wherehouse-labels -o media-default=LABEL_MEDIA
```

Use a roll whose printable area fits a 22 mm square. From an item or container, open **Print QR**
and select **Print QR label**. The Pi produces one QR-only PDF and returns the CUPS job ID. A queued
job confirms scheduler acceptance. Check the physical label and scan it to validate output. The
Pi checks the configured IPP endpoint before queueing. If the printer is unreachable or the queue
is missing, the dialog reports whether discovery can see the Brother on the network.

Repeat the web workflow with the printer powered off. Confirm discovery feedback and that no job
was queued. Power it back on, retry from the same dialog, and confirm one label prints with no
browser print dialog. Check the printer and label dimensions on physical hardware before relying
on this path.

### Physical validation

Run each check on a Pi 4 and Pi 5 with a discovery-capable image. Record the image version, the
application version, and the observed discovery IDs for each board.

| Check | Expected observation | Pi 4 | Pi 5 |
| --- | --- | --- | --- |
| QL-800 USB unplug and reconnect | Discover the QL-800 as `Usb`, unplug it and confirm it disappears on a fresh scan, then reconnect and confirm the same ID returns. | Pending | Pending |
| QL-820NWB network offline and back online | Discover it as `Network` from the same LAN with AirPrint enabled. Disconnect or power it off, wait for the mDNS announcement to expire, and confirm it disappears. Restore connectivity and confirm the same ID returns with the same advertisement. | Pending | Pending |
| Reboot | Record locally configured queue names and device assignments with `lpstat -v`. Reboot with both printers connected, then verify queue assignments and discovery IDs. | Pending | Pending |
| Signed application OTA | Record queue assignments and the checksums of `/etc/cups/cupsd.conf` and `/etc/cups/printers.conf` with a test queue configured. Install a signed application release, then verify the application version, matching checksums and queue assignments, and discovery of both printers. | Pending | Pending |

## SSH and Remote Administration

Public images default to SSH disabled and contain no developer credentials or universal password.
Explicit development builds may inject one public key. Appliance owners can later opt into key-only
Remote Administration in Settings without granting the application container arbitrary host access.
See [Remote Administration security](../architecture/remote-administration.md).
