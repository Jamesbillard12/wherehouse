import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

MODULE = Path(__file__).parents[1] / "release/build_release.py"
ROOT = Path(__file__).parents[3]
SPEC = importlib.util.spec_from_file_location("build_release", MODULE)
assert SPEC and SPEC.loader
release = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(release)

sys.path.insert(0, str(MODULE.parent))
try:
    from prepare_release import bumped_version
finally:
    sys.path.remove(str(MODULE.parent))


class ApplicationReleaseTests(unittest.TestCase):
    def test_release_workflow_uses_hosted_arm64_with_explicit_tools(self):
        workflow = (ROOT / ".github/workflows/application-release.yml").read_text()

        self.assertIn("runs-on: ubuntu-24.04-arm", workflow)
        self.assertNotIn("runs-on: [self-hosted, Linux, ARM64]", workflow)
        self.assertIn("uses: actions/setup-node@v4", workflow)
        self.assertIn("uses: astral-sh/setup-uv@v6", workflow)
        self.assertIn("uv python install 3.13", workflow)
        self.assertIn("docker info >/dev/null", workflow)

    def test_release_workflow_preserves_signing_and_immutable_publication(self):
        workflow = (ROOT / ".github/workflows/application-release.yml").read_text()

        self.assertIn("environment: appliance-release", workflow)
        self.assertIn("secrets.WHEREHOUSE_RELEASE_SIGNING_KEY_PEM", workflow)
        self.assertIn("secrets.WHEREHOUSE_RELEASE_PUBLIC_KEY_PEM", workflow)
        self.assertIn("Create or verify the release tag", workflow)
        self.assertIn('test "$(git rev-parse "refs/tags/$RELEASE_TAG^{commit}")" = "$RELEASE_SOURCE"', workflow)
        self.assertIn("Materialize and verify release keys", workflow)
        self.assertIn("Remove materialized release keys", workflow)
        self.assertIn("publish_release.py", workflow)

    def test_next_version_uses_semantic_order(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            (output / "0.1.9").mkdir()
            (output / "0.1.10").mkdir()
            self.assertEqual("0.1.11", release.next_version(output))

    def test_release_version_bump_uses_only_semantic_tags(self):
        tags = ["v0.1.9", "v0.1.10", "v2.0.0-rc1", "v4.01.0"]
        self.assertEqual("0.1.11", bumped_version(tags, "patch"))
        self.assertEqual("0.2.0", bumped_version(tags, "minor"))
        self.assertEqual("1.0.0", bumped_version(tags, "major"))
        self.assertEqual("0.1.0", bumped_version([], "patch"))

    def test_release_jobs_use_the_selected_source(self):
        workflow = (ROOT / ".github/workflows/application-release.yml").read_text()
        images = (ROOT / ".github/actions/build-pi-image/action.yml").read_text()
        self.assertEqual(2, workflow.count("source: ${{ needs.prepare.outputs.source }}"))
        self.assertIn("ref: ${{ needs.prepare.outputs.source }}", workflow)
        self.assertIn("ref: ${{ inputs.source }}", images)
        self.assertIn("needs.pi-images.result == 'success'", workflow)
        self.assertIn("cmp -s artifacts/ota/release.json", workflow)

    def test_invalid_versions_are_rejected(self):
        for value in ("1.2", "1.2.3.4", "v1.2.3", "1.02.3", "../1.2.3"):
            with self.assertRaises(SystemExit):
                release.version_tuple(value)

    def test_tag_and_plain_versions_have_one_canonical_value(self):
        self.assertEqual("1.2.3", release.version_from_ref("v1.2.3"))
        self.assertEqual("1.2.3", release.version_from_ref("1.2.3"))


if __name__ == "__main__":
    unittest.main()
