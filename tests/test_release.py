"""Safety boundaries of the repository-owned, explicitly declared preview publication."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"scripts"))


class FakeProvider:
    def __init__(self, tag=None, release=None):
        self.tag = tag
        self.release = release
        self.created = []
        self.verified = []

    def get_tag(self):
        return self.tag

    def get_release(self):
        return self.release

    def create(self, commit, dist):
        self.created.append((commit, dist))
        self.tag = {"object": {"type": "commit", "sha": commit}}
        self.release = {"tag_name": "v0.2.0-preview", "prerelease": True, "draft": False,
                        "assets": [{"name": "seamline-0.2.0-preview.tar.gz"}, {"name": "seamline-0.2.0-preview.tar.gz.sha256"}]}

    def verify_assets(self, dist):
        self.verified.append(dist)


class PreviewTests(unittest.TestCase):
    def test_publish_is_exact_and_idempotent(self):
        from publish_preview import publish
        provider = FakeProvider()
        sha = "a"*40
        dist = Path("verified")
        self.assertEqual(publish(provider, sha, dist), "published")
        self.assertEqual(provider.created, [(sha, dist)])
        self.assertEqual(provider.verified, [dist])
        self.assertEqual(publish(provider, sha, dist), "verified")
        self.assertEqual(provider.created, [(sha, dist)])
        self.assertEqual(publish(provider, "b"*40, dist), "already-published")
        self.assertEqual(len(provider.created), 1)

    def test_ambiguous_or_partial_existing_release_fails_closed(self):
        from publish_preview import publish
        sha = "a"*40
        tag = {"object": {"type": "commit", "sha": sha}}
        valid = {"tag_name": "v0.2.0-preview", "prerelease": True, "draft": False,
                 "assets": [{"name": "seamline-0.2.0-preview.tar.gz"}, {"name": "seamline-0.2.0-preview.tar.gz.sha256"}]}
        for provider in (FakeProvider(tag, None), FakeProvider(None, valid),
                         FakeProvider(tag, dict(valid, assets=[])),
                         FakeProvider(tag, dict(valid, draft=True)),
                         FakeProvider(tag, dict(valid, prerelease=False)),
                         FakeProvider({"object": {"type": "tag", "sha": sha}}, valid)):
            with self.subTest(provider=provider), self.assertRaises(ValueError):
                publish(provider, sha, Path("verified"))
            self.assertEqual(provider.created, [])

    def test_events_are_restricted_to_the_owned_main_push(self):
        from publish_preview import event_commit
        good = {"GITHUB_REPOSITORY":"Aneesh495/seamline","GITHUB_REPOSITORY_ID":"1509242651",
                "GITHUB_EVENT_NAME":"push","GITHUB_REF":"refs/heads/main","GITHUB_SHA":"a"*40}
        self.assertEqual(event_commit(good), "a"*40)
        for key,value in (("GITHUB_REPOSITORY","other/loadline"),("GITHUB_REPOSITORY_ID","1"),
                          ("GITHUB_EVENT_NAME","pull_request"),("GITHUB_REF","refs/heads/dev"),
                          ("GITHUB_SHA","bad")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                event_commit(dict(good, **{key:value}))

    def test_exact_archive_checksum_and_declaration(self):
        from publish_preview import validate_dist, validate_declaration
        self.assertEqual(validate_declaration(ROOT/"release/preview.json"), "v0.2.0-preview")
        with tempfile.TemporaryDirectory() as temp:
            dist=Path(temp)
            archive=dist/"seamline-0.2.0-preview.tar.gz"
            archive.write_bytes(b"test archive")
            digest=hashlib.sha256(archive.read_bytes()).hexdigest()
            sums=dist/"seamline-0.2.0-preview.tar.gz.sha256"
            sums.write_text(f"{digest}  seamline-0.2.0-preview.tar.gz\n")
            self.assertEqual(validate_dist(dist),digest)
            archive.write_bytes(b"changed archive")
            with self.assertRaises(ValueError):
                validate_dist(dist)
            archive.write_bytes(b"test archive")
            sums.write_text(f"{digest}  ../seamline-0.2.0-preview.tar.gz\n")
            with self.assertRaises(ValueError):
                validate_dist(dist)
            declaration=dist/"other.json"
            declaration.write_text(json.dumps({"tag":"v0.1.0-preview","title":"Seamline v0.1.0-preview","prerelease":True}))
            with self.assertRaises(ValueError):
                validate_declaration(declaration)
            declaration.write_text(json.dumps({"tag":"v9","title":"wrong","prerelease":False}))
            with self.assertRaises(ValueError):
                validate_declaration(declaration)
