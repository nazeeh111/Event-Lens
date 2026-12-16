"""Compare the source payload byte for byte under Unix and Windows Git settings."""

import subprocess
from pathlib import Path

import pytest

from scripts import package


@pytest.mark.skipif(not (package.ROOT / ".git").exists(), reason="Needs a Git checkout")
def test_source_archive_is_independent_of_checkout_preferences(monkeypatch):
    revision = package.git("rev-parse", "HEAD").decode().strip()
    reference = None
    for setting in ["true", "input", "false"]:

        def read_git(*args, config=setting):
            return subprocess.check_output(
                ["git", "-c", "core.autocrlf=" + config, *args], cwd=package.ROOT
            )

        monkeypatch.setattr(package, "git", read_git)
        items = package.sources(revision)
        if reference is not None:
            assert items == reference
        reference = items
        for name in ("Install.cmd", "Event Lens.cmd"):
            assert b"\r\n" in items[name] and b"\n" not in items[name].replace(b"\r\n", b"")
        for name in ("install.sh", "Event Lens.command"):
            assert b"\r" not in items[name]
        assert items["eventlens/decoy.wav"] == (Path(package.ROOT) / "eventlens/decoy.wav").read_bytes()
