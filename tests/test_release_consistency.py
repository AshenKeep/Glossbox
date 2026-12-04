"""Guards for automatic releases: the version must agree everywhere.

GitHub Actions publishes ghcr.io/ashenkeep/glossbox:<version> when
pyproject.toml has a version that has not been released yet, so a mismatch
here would publish the wrong thing. These tests stop that before the build.
"""

import re
import tomllib
from pathlib import Path

from glossbox import __version__

ROOT = Path(__file__).resolve().parent.parent


def _pyproject_version() -> str:
    with (ROOT / "pyproject.toml").open("rb") as fh:
        return tomllib.load(fh)["project"]["version"]


def test_version_is_semver():
    assert re.fullmatch(r"\d+\.\d+\.\d+", _pyproject_version())


def test_package_version_matches_pyproject():
    assert __version__ == _pyproject_version()


def test_changelog_has_entry_for_version():
    changelog = (ROOT / "CHANGELOG.md").read_text()
    assert f"## [{_pyproject_version()}]" in changelog, (
        "Add a CHANGELOG.md section for this version: its text becomes the release notes"
    )


def test_compose_uses_this_version():
    compose = (ROOT / "docker-compose.yml").read_text()
    tags = re.findall(r"image:\s*ghcr\.io/ashenkeep/glossbox:(\S+)", compose)
    assert tags == [_pyproject_version()]
