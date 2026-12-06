import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

RELEASE_DIR = Path(__file__).parents[1] / "release"
sys.path.insert(0, str(RELEASE_DIR))
try:
    import publish_release as release
finally:
    sys.path.remove(str(RELEASE_DIR))


class ReleasePublicationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "release.json"
        self.path.write_text("{}")
        self.assets = {self.path.name: self.path}
        self.digest = "sha256:" + hashlib.sha256(self.path.read_bytes()).hexdigest()

    def test_draft_becomes_public_after_uploaded_asset_digests_match(self):
        with (
            patch.object(release, "gh") as gh,
            patch.object(
                release,
                "read_release",
                side_effect=[
                    None,
                    {"isDraft": True, "assets": []},
                    {
                        "isDraft": True,
                        "assets": [{"name": self.path.name, "digest": self.digest}],
                    },
                ],
            ),
        ):
            gh.return_value.stdout = "[]"
            release.publish("v0.1.10", self.assets)
        self.assertEqual(
            ["list", "create", "upload", "edit"],
            [call.args[0] for call in gh.call_args_list],
        )
        self.assertIn("--draft", gh.call_args_list[1].args)
        self.assertIn("--draft=false", gh.call_args_list[-1].args)

    def test_existing_draft_assets_must_match(self):
        with (
            patch.object(release, "gh") as gh,
            patch.object(
                release,
                "read_release",
                return_value={
                    "isDraft": True,
                    "assets": [{"name": self.path.name, "digest": "wrong"}],
                },
            ),
        ):
            gh.return_value.stdout = "[]"
            with self.assertRaisesRegex(ValueError, "Refusing to replace"):
                release.publish("v0.1.10", self.assets)
        gh.assert_called_once()

    def test_failed_upload_verification_keeps_release_draft(self):
        with (
            patch.object(release, "gh") as gh,
            patch.object(
                release,
                "read_release",
                return_value={"isDraft": True, "assets": []},
            ),
        ):
            gh.return_value.stdout = "[]"
            with self.assertRaisesRegex(ValueError, "does not contain"):
                release.publish("v0.1.10", self.assets)
        self.assertEqual(["list", "upload"], [call.args[0] for call in gh.call_args_list])

    def test_older_release_cannot_replace_stable_feed(self):
        with patch.object(release, "gh") as gh:
            gh.return_value.stdout = '[{"tagName":"v0.1.10"}]'
            with self.assertRaisesRegex(ValueError, "Newer application release"):
                release.publish("v0.1.9", self.assets)
        gh.assert_called_once()


class ReleaseBundleTests(unittest.TestCase):
    def test_signature_and_tarball_checksums_gate_publication(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            private = root / "private.pem"
            public = root / "public.pem"
            subprocess.run(
                [
                    "openssl",
                    "genpkey",
                    "-algorithm",
                    "RSA",
                    "-pkeyopt",
                    "rsa_keygen_bits:2048",
                    "-out",
                    str(private),
                ],
                check=True,
                capture_output=True,
            )
            subprocess.run(
                [
                    "openssl",
                    "pkey",
                    "-in",
                    str(private),
                    "-pubout",
                    "-out",
                    str(public),
                ],
                check=True,
            )
            data = {
                "product": "WhereHouse",
                "architecture": "arm64",
                "channel": "stable",
                "version": "0.1.10",
            }
            for role in ("runtime", "updater"):
                name = f"wherehouse-{role}-0.1.10.tar"
                file = root / name
                file.write_text(role)
                digest = hashlib.sha256(file.read_bytes()).hexdigest()
                file.with_name(f"{name}.sha256").write_text(f"{digest}  {name}\n")
                data[f"{role}Sha256"] = digest
                data[f"{role}Size"] = file.stat().st_size
                data[f"{role}Url"] = (
                    f"https://github.com/example/wherehouse/releases/download/v0.1.10/{name}"
                )
            manifest = root / "release.json"
            manifest.write_text(json.dumps(data))
            subprocess.run(
                [
                    "openssl",
                    "dgst",
                    "-sha256",
                    "-sign",
                    str(private),
                    "-out",
                    str(root / "release.json.sig"),
                    str(manifest),
                ],
                check=True,
            )
            assets = release.verify_release(root, "v0.1.10", "example/wherehouse", public, None)
            self.assertEqual(6, len(assets))
            images = root / "images"
            for board in ("pi4", "pi5"):
                folder = images / f"wherehouse-{board}-0.1.10"
                folder.mkdir(parents=True)
                image = folder / f"wherehouse-{board}-0.1.10.img.xz"
                image.write_bytes(b"image")
                digest = hashlib.sha256(image.read_bytes()).hexdigest()
                image.with_suffix(".xz.sha256").write_text(f"{digest}  {image.name}\n")
                image.with_suffix(".xz.json").write_text(
                    json.dumps(
                        {
                            "product": "WhereHouse",
                            "version": "0.1.10",
                            "applicationVersion": "0.1.10",
                            "device": board,
                            "architecture": "arm64",
                            "imageProfile": "production",
                            "sshMode": "disabled",
                        }
                    )
                )
            self.assertEqual(
                12,
                len(release.verify_release(root, "v0.1.10", "example/wherehouse", public, images)),
            )
            image.with_suffix(".xz.json").write_text('{"device":"pi4"}')
            with self.assertRaisesRegex(ValueError, "Image metadata does not match"):
                release.verify_release(root, "v0.1.10", "example/wherehouse", public, images)
            (root / "wherehouse-runtime-0.1.10.tar").write_text("tampered")
            with self.assertRaisesRegex(ValueError, "Checksum"):
                release.verify_release(root, "v0.1.10", "example/wherehouse", public, None)
            manifest.write_text("{}")
            with self.assertRaises(subprocess.CalledProcessError):
                release.verify_release(root, "v0.1.10", "example/wherehouse", public, None)
