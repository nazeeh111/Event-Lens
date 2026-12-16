"""Sign a generated launcher in staging before making its distribution archive."""

import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path


def seal(dest):
    dest = dest.resolve(strict=True)
    if dest.name != "Event Lens.app" or not (dest / "Contents/MacOS/EventLens").is_file():
        raise ValueError("Expected a generated Event Lens application")
    with tempfile.TemporaryDirectory() as scratch:
        stage = Path(scratch) / dest.name
        shutil.copytree(dest, stage, copy_function=shutil.copy)
        subprocess.run(["codesign", "--force", "--sign", "-", str(stage)], check=True)
        subprocess.run(["codesign", "--verify", "--strict", str(stage)], check=True)
        package = Path(scratch) / "Event-Lens-macOS.zip"
        # Preserve the launcher's executable bit without copying Finder metadata,
        # resource forks or AppleDouble sidecars into the public archive.
        with zipfile.ZipFile(package, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
            for file in sorted(stage.rglob("*")):
                if file.is_symlink() or file.name.startswith("."):
                    raise ValueError("Unexpected hidden file or link in the macOS package")
                if file.is_file():
                    archive.write(file, file.relative_to(stage.parent))
        check = Path(scratch) / "expanded"
        subprocess.run(["ditto", "-x", "-k", str(package), str(check)], check=True)
        subprocess.run(["codesign", "--verify", "--strict", str(check / dest.name)], check=True)
        shutil.copytree(stage, dest, dirs_exist_ok=True, copy_function=shutil.copy)
        if dest.parent.name == "macOS":
            shutil.copyfile(package, dest.parent / package.name)
        subprocess.run(["codesign", "--verify", str(dest)], check=True)


if __name__ == "__main__":
    seal(Path(sys.argv[1]))
