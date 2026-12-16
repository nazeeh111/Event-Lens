"""Build platform downloads using only an allowlist from one committed tree."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import plistlib
import re
import shutil
import stat
import subprocess
import tarfile
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = "https://github.com/nazeeh111/Event-Lens"
APP = re.compile(
    r"eventlens/(?:[a-z_]+\.py|decoy\.wav|ui/(?:app\.js|audio\.js|capture\.js|style\.css|index\.html|mark\.svg))"
)
COMMON = {"LICENSE", "pyproject.toml", "examples/tone-flash.json"}
SCRIPTS = {"Windows": ("Install.cmd", "Event Lens.cmd"), "Linux": ("install.sh", "Event Lens.command")}
MAC = {"Info.plist", "MacOS/EventLens", "_CodeSignature/CodeResources", "Resources/AppIcon.icns"}


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def sources(revision):
    allowed = COMMON.union(*SCRIPTS.values(), {"README.md"})
    items = {}
    payload = git("archive", "--format=tar", revision, "eventlens", *sorted(allowed))
    with tarfile.open(fileobj=io.BytesIO(payload)) as tf:
        for member in tf:
            if member.isdir():
                continue
            if not member.isfile() or not (member.name in allowed or APP.fullmatch(member.name)):
                raise ValueError("Unrecognized release member " + member.name)
            data = tf.extractfile(member).read()
            if b"/Users/" in data or b"BEGIN PRIVATE KEY" in data:
                raise ValueError("Unexpected private marker")
            items[member.name] = data
    assert allowed <= set(items)
    assert {"eventlens/__init__.py", "eventlens/ui/app.js", "eventlens/decoy.wav"} <= set(items)
    return items


def make_zip(path, entries, epoch):
    with zipfile.ZipFile(path, "x", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for name, data in sorted(entries.items()):
            item = zipfile.ZipInfo(name, time.gmtime(epoch)[:6])
            item.create_system = 3
            item.external_attr = (stat.S_IFREG | 0o644) << 16
            z.writestr(item, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    with zipfile.ZipFile(path) as z:
        assert z.testzip() is None
        assert {n: z.read(n) for n in z.namelist()} == entries


def make_tar(path, entries, epoch):
    with (
        path.open("xb") as fp,
        gzip.GzipFile(filename="", fileobj=fp, mode="wb", mtime=epoch) as gz,
        tarfile.open(fileobj=gz, mode="w") as tf,
    ):
        for name, data in sorted(entries.items()):
            item = tarfile.TarInfo(name)
            item.mtime = epoch
            item.mode = 0o755 if name.endswith((".command", ".sh")) else 0o644
            item.size = len(data)
            tf.addfile(item, io.BytesIO(data))
    with tarfile.open(path) as tf:
        assert {m.name: tf.extractfile(m).read() for m in tf} == entries


def installer(items, system, revision):
    entries = {n: b for n, b in items.items() if APP.fullmatch(n) or n in COMMON or n in SCRIPTS[system]}
    first, second = SCRIPTS[system]
    if system == "Linux":
        launch = f'Run `sh {first}` once, then `sh "{second}"` to launch.'
    else:
        launch = f"Open `{first}` once, then launch `{second}`."
    instructions = f"""# Event Lens for {system}

Extract this entire folder to a writable location. {launch} Keep the folder in place. Setup downloads a local Python environment and CPU models. Subsequent use is offline.

Choose **Try the sample**. The two-second rule finds one match. Change **Within** to five seconds and click **Find** to see two. Use **Live alerts** to preview and explicitly start a replay or device.

[Instructions and complete source]({REPO}/tree/{revision}) · [Local API]({REPO}/blob/{revision}/docs/API.md) · [Model sources]({REPO}/blob/{revision}/docs/MODELS.md) · [Measured limitations]({REPO}/blob/{revision}/docs/MEASUREMENTS.md)

Event Lens source is under the MIT license. Third-party downloads have their own terms.
"""
    entries["README.md"] = instructions.encode()
    return {"Event-Lens/" + name: body for name, body in entries.items()}


def verify_mac(path, items, revision):
    top = "Event Lens.app/Contents/"
    expected = {
        "Resources/engine/" + n: v
        for n, v in items.items()
        if APP.fullmatch(n) or n in {"README.md", "pyproject.toml", "install.sh", "LICENSE"}
    }
    with zipfile.ZipFile(path) as z:
        assert z.testzip() is None
        names = {top + n for n in set(expected) | MAC}
        assert set(z.namelist()) == names and len(z.namelist()) == len(names)
        for n in z.infolist():
            assert stat.S_ISREG(n.external_attr >> 16)
            assert b"/Users/" not in z.read(n) and b"/private/var/folders/" not in z.read(n)
        info = plistlib.loads(z.read(top + "Info.plist"))
        assert info["EventLensSourceRevision"] == revision[:12] and not info["EventLensInProject"]
        assert z.getinfo(top + "MacOS/EventLens").external_attr >> 16 & 0o111
        for n, b in expected.items():
            assert z.read(top + n) == b, n


def trials(folder, items, revision):
    cases = json.loads((folder / "acceptance.json").read_text())
    assert [c["trial"] for c in cases] == [1, 4]
    entries = {"tone-flash.json": items["examples/tone-flash.json"]}
    table = []
    for case in cases:
        name = f"trial-{case['trial']}.mp4"
        entries[name] = (folder / name).read_bytes()
        assert sha256(entries[name]) == case["sha256"]
        assert [(r["window"], r["alerts"], r["saved"]) for r in case["runs"]] == [
            (2000, 1, 1),
            (5000, 2, 2),
        ]
        table.append(
            dict(
                file=name,
                sha256=case["sha256"],
                labels=case["labels"],
                expected_ms={r["window"]: r["points"] for r in case["runs"]},
            )
        )
    entries["trials.json"] = (
        json.dumps(dict(revision=revision, trials=table), indent=2) + "\n"
    ).encode()
    entries["README.txt"] = (
        "Event Lens generated test videos\n\n"
        "Add both videos. Use the built-in Tone then flash rule. At two seconds each video has one match. At five seconds each has two. "
        "Select Live alerts and preview one saved video before starting its replay. The reversed pair and the spoken sentence should never alert.\n\n"
        f"Reproduce with {REPO}/blob/{revision}/scripts/accept.py\n"
    ).encode()
    return entries


def build(out, mac=None, accepted=None):
    if not __debug__:
        raise RuntimeError("Archive validation requires assertions")
    revision = git("rev-parse", "HEAD").decode().strip()
    epoch = int(git("show", "-s", "--format=%ct", revision))
    items = sources(revision)
    if mac is not None:
        verify_mac(mac, items, revision)
    out.mkdir(parents=True, exist_ok=False)
    make_zip(out / "Event-Lens-Windows.zip", installer(items, "Windows", revision), epoch)
    make_tar(out / "Event-Lens-Linux.tar.gz", installer(items, "Linux", revision), epoch)
    if mac is not None:
        shutil.copyfile(mac, out / "Event-Lens-macOS.zip")
    if accepted is not None:
        make_zip(out / "Event-Lens-trials.zip", trials(accepted, items, revision), epoch)
    sums = "".join(f"{sha256(p.read_bytes())}  {p.name}\n" for p in sorted(out.iterdir()))
    (out / "SHA256SUMS").write_bytes(sums.encode("ascii"))
    print(revision)
    print(sums)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("out", type=Path)
    p.add_argument("--mac", type=Path)
    p.add_argument("--trials", type=Path)
    args = p.parse_args()
    build(args.out, args.mac, args.trials)
