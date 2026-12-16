"""Verify every downloaded archive against a separately supplied release digest."""

import argparse
import hmac
import json
import re
import tarfile
import zipfile
from pathlib import Path

from scripts.package import git, installer, sha256, sources, verify_mac

ARCHIVES = {
    "Event-Lens-macOS.zip",
    "Event-Lens-Linux.tar.gz",
    "Event-Lens-Windows.zip",
    "Event-Lens-trials.zip",
}


def verify(folder, expected):
    if not __debug__:
        raise RuntimeError("Release verification requires assertions")
    checksum = (folder / "SHA256SUMS").read_bytes()
    if not re.fullmatch("[a-f0-9]{64}", expected) or not hmac.compare_digest(sha256(checksum), expected):
        raise ValueError("Unexpected release manifest")
    lines = [line.split("  ") for line in checksum.decode("ascii").splitlines()]
    if len(lines) != len(ARCHIVES) or {name for _, name in lines} != ARCHIVES:
        raise ValueError("Incomplete list of archives")
    for digest, name in lines:
        if not hmac.compare_digest(sha256((folder / name).read_bytes()), digest):
            raise ValueError("Checksum mismatch for " + name)
    revision = git("rev-parse", "HEAD").decode().strip()
    items = sources(revision)
    verify_mac(folder / "Event-Lens-macOS.zip", items, revision)
    expected_windows = installer(items, "Windows", revision)
    with zipfile.ZipFile(folder / "Event-Lens-Windows.zip") as z:
        assert len(z.namelist()) == len(expected_windows)
        assert {n: z.read(n) for n in z.namelist()} == expected_windows
    expected_linux = installer(items, "Linux", revision)
    with tarfile.open(folder / "Event-Lens-Linux.tar.gz") as t:
        files = t.getmembers()
        assert len(files) == len(expected_linux)
        assert all(f.isfile() for f in files)
        assert {f.name: t.extractfile(f).read() for f in files} == expected_linux
    with zipfile.ZipFile(folder / "Event-Lens-trials.zip") as z:
        assert sorted(z.namelist()) == sorted(
            ["trial-1.mp4", "trial-4.mp4", "tone-flash.json", "trials.json", "README.txt"]
        )
        assert z.read("tone-flash.json") == items["examples/tone-flash.json"]
        details = json.loads(z.read("trials.json"))
        assert details["revision"] == revision
        assert [t["file"] for t in details["trials"]] == ["trial-1.mp4", "trial-4.mp4"]
        for trial in details["trials"]:
            assert sha256(z.read(trial["file"])) == trial["sha256"]
    print("All checksums, committed sources, packaged rules and trial identities verified at", revision)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("folder", type=Path)
    p.add_argument("sha256sums_digest")
    args = p.parse_args()
    verify(args.folder, args.sha256sums_digest)
