#!/usr/bin/env bash
# PSIS model safe-copy backup: copy a model directory, then verify hashes + revision consistency.
# usage: safe_copy.sh <src-model-dir> <dst-backup-dir>
# gates: (1) per-file sha256 source==dest  (2) counter >= draft >= previous
# on gate failure: re-copy in an idle window; never hand-edit the copy.
set -euo pipefail

SRC="${1:?usage: safe_copy.sh <src-model-dir> <dst-backup-dir>}"
DST="${2:?usage: safe_copy.sh <src-model-dir> <dst-backup-dir>}"

[ -d "$SRC" ] || { echo "SRC not a directory: $SRC" >&2; exit 1; }
[ -e "$DST" ] && { echo "DST already exists (refusing to overwrite): $DST" >&2; exit 1; }
mkdir -p "$(dirname "$DST")"
cp -a "$SRC" "$DST"

A=$(cd "$SRC" && find . -type f -exec sha256sum {} \; | sort)
B=$(cd "$DST" && find . -type f -exec sha256sum {} \; | sort)
[ "$A" = "$B" ] || { echo "HASH MISMATCH between source and copy" >&2; exit 2; }

python - "$DST" <<'PY'
import io, json, os, sys

d = sys.argv[1]
rev = lambda f: json.load(io.open(os.path.join(d, f), encoding="utf-8")).get("revision")
counter = int(io.open(os.path.join(d, "revision.counter"), encoding="utf-8").read().strip())
draft = rev("draft.json")
prev = rev("previous.json") if os.path.exists(os.path.join(d, "previous.json")) else None
assert counter >= draft, f"counter {counter} < draft {draft}"
assert prev is None or draft >= prev, f"draft {draft} < previous {prev}"
print(f"CONSISTENT draft={draft} previous={prev} counter={counter}")
PY

echo "BACKUP-OK $DST"