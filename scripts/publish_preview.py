"""Publish one declared preview from the verified, same-run source artifact."""
from __future__ import annotations

from collections.abc import Mapping
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from urllib.error import HTTPError
from urllib.request import Request, urlopen

TAG = "v0.3.0-preview"
TITLE = "Seamline v0.3.0-preview"
REPOSITORY = "Aneesh495/seamline"
REPOSITORY_ID = "1509242651"
ASSETS = ("seamline-0.3.0-preview.tar.gz", "seamline-0.3.0-preview.tar.gz.sha256")
DECLARATION = {"tag": TAG, "title": TITLE, "prerelease": True}


def event_commit(env: Mapping[str, str]) -> str:
    if (env.get("GITHUB_REPOSITORY") != REPOSITORY
            or env.get("GITHUB_REPOSITORY_ID") != REPOSITORY_ID
            or env.get("GITHUB_EVENT_NAME") != "push"
            or env.get("GITHUB_REF") != "refs/heads/main"):
        raise ValueError("Preview publication requires the owned main push")
    commit = env.get("GITHUB_SHA", "")
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("Invalid source commit")
    return commit


def validate_declaration(path: Path) -> str:
    raw = path.read_text(encoding="utf-8")
    def unique(pairs):
        values = {}
        for key, value in pairs:
            if key in values:
                raise ValueError("Duplicate release declaration field")
            values[key] = value
        return values
    declared = json.loads(raw, object_pairs_hook=unique)
    if declared != DECLARATION or declared.get("prerelease") is not True:
        raise ValueError("Unexpected preview declaration")
    return TAG


def validate_dist(dist: Path) -> str:
    if sorted(p.name for p in dist.iterdir()) != sorted(ASSETS):
        raise ValueError("Unexpected release artifact members")
    for name in ASSETS:
        path = dist/name
        if path.is_symlink() or not path.is_file():
            raise ValueError("Release artifact must contain regular files")
    with (dist/ASSETS[0]).open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    expected = f"{digest}  {ASSETS[0]}\n"
    if (dist/ASSETS[1]).read_text(encoding="ascii") != expected:
        raise ValueError("Release archive checksum mismatch")
    return digest


def _tag_sha(tag) -> str:
    if not isinstance(tag, dict) or not isinstance(tag.get("object"), dict):
        raise ValueError("Missing preview tag")
    obj = tag["object"]
    if obj.get("type") != "commit" or not re.fullmatch(r"[0-9a-f]{40}", obj.get("sha", "")):
        raise ValueError("Preview tag must directly identify a commit")
    return obj["sha"]


def _validate_release(release):
    if (not isinstance(release, dict) or release.get("tag_name") != TAG
            or release.get("prerelease") is not True or release.get("draft") is not False
            or sorted(x.get("name", "") for x in release.get("assets", [])) != sorted(ASSETS)):
        raise ValueError("Existing preview is incomplete or unexpected; no mutation performed")


def publish(provider, commit: str, dist: Path) -> str:
    tag = provider.get_tag()
    release = provider.get_release()
    if tag is None and release is None:
        provider.create(commit, dist)
        if _tag_sha(provider.get_tag()) != commit:
            raise ValueError("Published tag does not identify the verified source commit")
        _validate_release(provider.get_release())
        provider.verify_assets(dist)
        return "published"
    # Never move an existing tag or repair a partial release automatically.
    existing = _tag_sha(tag)
    _validate_release(release)
    if existing != commit:
        return "already-published"
    provider.verify_assets(dist)
    return "verified"


class GitHubProvider:
    """Normal release operations with the job's ephemeral repository token."""

    def __init__(self, token: str):
        if not token:
            raise ValueError("Repository release job token missing")
        self.token = token

    def _get(self, suffix):
        request = Request(f"https://api.github.com/repos/{REPOSITORY}/{suffix}",
                          headers={"Authorization": f"Bearer {self.token}",
                                   "Accept": "application/vnd.github+json",
                                   "X-GitHub-Api-Version": "2022-11-28"})
        try:
            with urlopen(request, timeout=20) as response:
                return json.load(response)
        except HTTPError as exc:
            if exc.code == 404:
                return None
            raise

    def get_tag(self):
        return self._get(f"git/ref/tags/{TAG}")

    def get_release(self):
        return self._get(f"releases/tags/{TAG}")

    def create(self, commit, dist):
        subprocess.run(["gh", "release", "create", TAG, "--repo", REPOSITORY,
                        "--target", commit, "--title", TITLE, "--prerelease",
                        "--notes", "Verified Linux x86-64 CUE v0.18.1 contract evolution and bounded minimum-wave, edit-aware migration rollout source preview. "
                        "Verify seamline-0.3.0-preview.tar.gz.sha256, extract, bootstrap the pinned runtime, and run make test.",
                        *[str(dist/name) for name in ASSETS]], check=True, timeout=120)

    def verify_assets(self, dist):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp)
            subprocess.run(["gh", "release", "download", TAG, "--repo", REPOSITORY,
                            "--dir", tmp, *sum((["--pattern", name] for name in ASSETS), [])],
                           check=True, timeout=120)
            validate_dist(target)
            for name in ASSETS:
                if (target/name).read_bytes() != (dist/name).read_bytes():
                    raise ValueError("Downloaded release asset differs from verified source artifact")


def main():
    root = Path(__file__).resolve().parents[1]
    commit = event_commit(os.environ)
    validate_declaration(root/"release"/"preview.json")
    dist = Path(sys.argv[1]).resolve()
    print("Verified artifact SHA-256:", validate_dist(dist))
    print("Preview result:", publish(GitHubProvider(os.environ.get("GH_TOKEN", "")), commit, dist))


if __name__ == "__main__":
    main()
