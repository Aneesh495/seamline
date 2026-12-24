#!/usr/bin/env python3
"""Write a deterministic source distribution and sidecar SHA-256 digest."""
import argparse
import gzip
import hashlib
import io
from pathlib import Path, PurePosixPath
import re
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "scripts/package-files.txt"
EXECUTABLES = {"bin/seamline", "scripts/bootstrap-cue.sh"}


def files():
    paths = MANIFEST.read_text(encoding="utf-8").splitlines()
    if paths != sorted(set(paths)) or not paths:
        raise ValueError("package file list must be nonempty, unique and sorted")
    for relative in paths:
        path = PurePosixPath(relative)
        if (path.is_absolute() or ".." in path.parts or str(path) != relative
                or any(part.startswith(".") or part == "__pycache__" for part in path.parts)):
            raise ValueError(f"ineligible package path: {relative}")
        source = ROOT / relative
        if not source.is_file() or source.resolve(strict=True) != source:
            raise ValueError(f"package path is missing or nonregular: {relative}")
        yield relative, source.read_bytes()


def package(destination):
    version = (ROOT / "VERSION").read_text().strip()
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[a-z0-9.-]+)?", version):
        raise ValueError("invalid distribution version")
    destination = destination.absolute()
    checksum = destination.with_name(destination.name + ".sha256")
    if destination.exists() or checksum.exists() or destination.is_symlink() or checksum.is_symlink():
        raise ValueError("package destination or checksum already exists")
    # Materialize and validate the explicit manifest before writing anything.
    entries = list(files())
    with tempfile.TemporaryDirectory(prefix=".seamline-package-", dir=destination.parent) as staging:
        archive = Path(staging) / "source.tar.gz"
        with archive.open("wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as compressed:
            with tarfile.open(fileobj=compressed, mode="w", format=tarfile.USTAR_FORMAT) as tar:
                for relative, content in entries:
                    member = tarfile.TarInfo(f"seamline-{version}/{relative}")
                    member.size = len(content)
                    member.mode = 0o755 if relative in EXECUTABLES else 0o644
                    member.mtime = 0
                    member.uid = member.gid = 0
                    member.uname = member.gname = ""
                    tar.addfile(member, io.BytesIO(content))
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        # Exclusive creation prevents accidentally replacing an existing release.
        with destination.open("xb") as output:
            output.write(archive.read_bytes())
        try:
            with checksum.open("x", encoding="utf-8") as output:
                output.write(f"{digest}  {destination.name}\n")
        except OSError:
            destination.unlink()
            raise
    print(f"{digest}  {destination}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        package(args.output)
    except (OSError, ValueError) as exc:
        print(f"seamline package: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
