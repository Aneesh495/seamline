#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
version=0.18.1
digest=94ea726212617b7bcfaca76d93f4750828c5f4998e52f787d04f14ac159dde39
case "$(uname -s):$(uname -m)" in
    Linux:x86_64|Linux:amd64) ;;
    *) printf '%s\n' 'This pinned binary bootstrap supports Linux amd64. Install CUE v0.18.1 separately for other platforms.' >&2; exit 2 ;;
esac
mkdir -p "$root/.build"
tmp=$(mktemp -d "$root/.build/bootstrap.XXXXXX")
trap 'rm -rf "$tmp"' EXIT HUP INT TERM
archive=$tmp/cue.tar.gz
if [ -n "${CUE_ARCHIVE:-}" ]; then
    cp "$CUE_ARCHIVE" "$archive"
else
    curl --fail --silent --show-error --location --max-time 240 \
        "https://github.com/cue-lang/cue/releases/download/v$version/cue_v${version}_linux_amd64.tar.gz" -o "$archive"
fi
printf '%s  %s\n' "$digest" "$archive" | sha256sum -c -
tar -xzf "$archive" -C "$tmp" cue
install -m 0755 "$tmp/cue" "$root/.build/cue"
"$root/.build/cue" version | sed -n '1p'
