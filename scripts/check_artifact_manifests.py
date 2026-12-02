#!/usr/bin/env python3
"""Stored-evidence manifests: schema guard and hash verifier (issue #331).

New simulation evidence no longer lands in git. Its bytes go to the fleet
artifact store through ``klt artifact put`` (``sim/harness/evidence_store.py``,
``sim/run_store_evidence.py``) and git keeps a **manifest** per run under
``manifests/artifacts/<bench>-<run-id>.manifest.json`` plus the run's Markdown
summary under ``sim/<bench>/``. Evidence bytes are private; manifests are
public (operator decision 1.1, 2026-10-22). This script is the git-side check
of that contract. Two subcommands:

``check --tree REV``
    Reads every manifest committed in ``REV`` from git, including manifests
    outside the sparse checkout. The checker needs ``scripts/`` and its shared
    validator in ``sim/harness/``; from a scripts-only checkout run
    ``git sparse-checkout add sim/harness``. It fails if a manifest has a wrong
    schema, an unknown or missing field, a ``uri`` that is not the logical
    ``artifact:<key>`` (an ``s3`` bucket uri or any other scheme is refused),
    a key that does not end in the entry's sha256, a ``name`` that is not a
    canonical ``sim/...`` path, or a duplicate name. It also fails if any file under the git-ignored scratch tree
    ``sim/.work/`` is tracked, and fails if any entry's ``name`` is a tracked
    path in ``REV``: the point of a manifest is that the bytes are *not*
    committed, so a blob beside its own manifest is the fallback this repo
    forbids. ``check`` never contacts the broker and says so: schema-valid
    is not hash-verified.

``verify MANIFEST...``
    Fetches every entry through the broker named by ``$KLT_ARTIFACT_BROKER``
    and recomputes its sha256 and size against the manifest and against the
    digest the broker's object key names (the same rules as
    ``klt artifact verify``; this is a stdlib twin so CI and the guard tests
    need no ``klt`` install). Each entry is ``ok``, ``missing``,
    ``size_mismatch``, ``hash_mismatch`` or ``key_mismatch``.

Fail closed. No broker configured, an unreachable broker or a broker refusal
other than "not found" is exit 2, never success and never a schema-only pass.

The broker hands out short-lived presigned URLs. They are bearer credentials:
this script keeps them in memory, never prints, logs or writes them, and
reports a failed transfer by HTTP status only. No URL, host name or bucket is
configured in this repository; the broker URL comes from the environment.

Exit codes: 0 ok; 1 a manifest is invalid or names a committed blob
(``check``) or is unreadable (``verify``); 2 usage, git or broker error;
3 ``verify`` ran and at least one entry is missing or mismatched.

Stdlib only; ``check`` needs ``git`` on PATH.
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import posixpath
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
EXIT_OK, EXIT_INVALID, EXIT_ERROR, EXIT_FAILED = 0, 1, 2, 3
if __name__ == "__main__" and not (REPO_ROOT / "sim/harness/evidence_store.py").is_file():
    print("ERROR: missing sim/harness/evidence_store.py. In a sparse checkout, "
          "run `git sparse-checkout add sim/harness`.", file=sys.stderr)
    sys.exit(EXIT_ERROR)
sys.path.insert(0, str(REPO_ROOT / "sim"))

from harness import evidence_store as es  # noqa: E402

MANIFEST_DIR = f"{es.MANIFEST_DIR.as_posix()}/"
#: Git-ignored staging tree for raw run outputs (``.gitignore``); nothing under
#: it may ever be tracked.
SCRATCH_DIR = "sim/.work/"
MANIFEST_RE = re.compile(r"^manifests/artifacts/[A-Za-z0-9][A-Za-z0-9._-]*\.manifest\.json$")
DIR_FILES_ALLOWED = {"manifests/artifacts/README.md"}

ENV_BROKER = es.ENV_BROKER
SCHEMA_VERSION = es.SCHEMA_VERSION
KIND = es.KIND
REQUIRED = es.REQUIRED
OPTIONAL = es.OPTIONAL
PRODUCER_FIELDS = es.PRODUCER_FIELDS
SHA256_RE = es.SHA256_RE
URI_RE = es.URI_RE
REPO_RE = es.REPO_RE

uri_key = es.uri_key
repo_from_key = es.repo_from_key
canonical_name = es.canonical_name
entry_problems = es.entry_problems
manifest_problems = es.manifest_problems

BROKER_TIMEOUT_S = 60
TRANSFER_TIMEOUT_S = 600
CHUNK = 1 << 20
MAX_BROKER_BODY = 1 << 20


class ToolError(Exception):
    """Git or broker failure: exit 2, fail closed."""


# --------------------------------------------------------------------------
# check: committed manifests in a tree
# --------------------------------------------------------------------------


def git(repo: str, *args: str) -> bytes:
    try:
        p = subprocess.run(["git", "-C", repo, *args], stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, check=False,
                           env={**os.environ, "GIT_NO_LAZY_FETCH": "1"})
    except OSError as exc:
        raise ToolError(f"cannot run git: {exc}") from exc
    if p.returncode != 0:
        raise ToolError(f"git {' '.join(args)} failed: "
                        f"{p.stderr.decode('utf-8', 'replace').strip()}")
    return p.stdout


def tracked_paths(repo: str, tree: str) -> dict[str, tuple[str, str]]:
    """``{path: (mode, type)}`` of every entry in ``tree`` (recursive)."""
    out = {}
    for rec in git(repo, "ls-tree", "-r", "-z", tree).split(b"\0"):
        if not rec:
            continue
        meta, _, name = rec.partition(b"\t")
        mode, typ, _ = meta.decode().split(" ")
        out[name.decode("utf-8", "surrogateescape")] = (mode, typ)
    return out


def check(repo: str, rev: str) -> int:
    if rev.startswith("-"):
        raise ToolError(f"invalid revision {rev!r}")
    tree = git(repo, "rev-parse", "--verify", "--quiet", "--end-of-options",
               f"{rev}^{{tree}}").decode().strip()
    if not tree:
        raise ToolError(f"revision {rev!r} is unavailable")
    paths = tracked_paths(repo, tree)
    errors: list[str] = []
    for path in sorted(p for p in paths if p.startswith(SCRATCH_DIR)):
        errors.append(f"{path}: staged raw output is tracked; {SCRATCH_DIR} is "
                      "git-ignored scratch and its bytes belong in the artifact store")
    manifests = 0
    entries = 0
    for path in sorted(p for p in paths if p.startswith(MANIFEST_DIR)):
        mode, typ = paths[path]
        if path in DIR_FILES_ALLOWED:
            continue
        if not MANIFEST_RE.match(path) or typ != "blob" or mode == "120000":
            errors.append(f"{path}: only <bench>-<run-id>.manifest.json files (and "
                          "README.md) belong in manifests/artifacts/")
            continue
        try:
            manifest = json.loads(git(repo, "show", f"{tree}:{path}").decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            errors.append(f"{path}: not valid JSON: {exc}")
            continue
        problems = manifest_problems(manifest)
        errors += [f"{path}: {p}" for p in problems]
        if problems:
            continue
        manifests += 1
        for entry in manifest["entries"]:
            entries += 1
            if entry["name"] in paths:
                errors.append(
                    f"{path}: {entry['name']} is committed in the tree; stored "
                    "evidence bytes must not also be committed (no blob fallback)")
    if errors:
        print(f"FAIL: {len(errors)} stored-evidence manifest problem(s) in {rev}:",
              file=sys.stderr)
        for e in errors:
            print(f"  {e}", file=sys.stderr)
        return EXIT_INVALID
    print(f"OK: {manifests} manifest(s), {entries} entr{'y' if entries == 1 else 'ies'} "
          f"in {MANIFEST_DIR} of {rev}: schema valid, no stored bytes committed. "
          "Bytes NOT hash-verified here (no broker contact); run "
          f"`{posixpath.basename(__file__)} verify <manifest>` with ${ENV_BROKER} set.")
    return EXIT_OK


# --------------------------------------------------------------------------
# verify: fetch through the broker and re-hash
# --------------------------------------------------------------------------


def _http_parts(url: str, what: str):
    return es.parse_http_url(url, what, allow_query=True, error_cls=ToolError)


def _conn(parts, timeout):
    return es.open_http_connection(parts, timeout)


class Broker(es.Broker):
    """``POST <base>/v1/<op>`` with a JSON body. Holds no credential: the broker
    identifies callers by network identity."""

    unreachable_message = "cannot reach the artifact broker"

    def __init__(self, base: str):
        super().__init__(base, timeout=BROKER_TIMEOUT_S, max_body=MAX_BROKER_BODY,
                         error_cls=ToolError, unreachable_detail="failing closed")


def _refused(op: str, status: int, payload: dict) -> ToolError:
    err = payload.get("error") if isinstance(payload.get("error"), str) else f"http_{status}"
    msg = payload.get("message") if isinstance(payload.get("message"), str) else ""
    return ToolError(f"artifact broker refused {op} (HTTP {status}): {err}: {msg}")


def _fetch_hash(url: str) -> tuple[str, int]:
    """GET a presigned URL and return (sha256, size) of the body. The URL is
    never named in any message."""
    parts = _http_parts(url, "the presigned URL")
    target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    conn = _conn(parts, TRANSFER_TIMEOUT_S)
    h = hashlib.sha256()
    n = 0
    try:
        conn.request("GET", target)
        resp = conn.getresponse()
        if resp.status != 200:
            resp.read(64 << 10)
            raise ToolError(f"presigned GET was rejected: HTTP {resp.status}")
        while chunk := resp.read(CHUNK):
            h.update(chunk)
            n += len(chunk)
    except (OSError, http.client.HTTPException) as exc:
        raise ToolError(f"presigned GET failed: {type(exc).__name__}") from None
    finally:
        conn.close()
    return h.hexdigest(), n


def verify_entry(broker: Broker, entry: dict) -> dict:
    key = uri_key(entry["uri"])
    repo = repo_from_key(key) or entry["producer"]["loom.repo"]
    if not REPO_RE.match(repo):
        raise ToolError(f"entry {entry['sha256']}: repo {repo!r} is not owner/name")
    result = {"sha256": entry["sha256"], "name": entry.get("name"), "size": entry["size"]}
    req = {"kind": entry["kind"], "repo": repo, "sha256": entry["sha256"]}
    status, stat = broker.call("stat", req)
    if status == 404:
        return {**result, "status": "missing"}
    if status != 200:
        raise _refused("stat", status, stat)
    if stat.get("exists") is not True:
        return {**result, "status": "missing"}
    if isinstance(stat.get("size"), int) and stat["size"] != entry["size"]:
        return {**result, "status": "size_mismatch", "stored_size": stat["size"]}
    status, got = broker.call("get", req)
    if status == 404:
        return {**result, "status": "missing"}
    if status != 200:
        raise _refused("get", status, got)
    answer_key = got.get("key")
    if not isinstance(answer_key, str) or answer_key != key \
            or answer_key.rsplit("/", 1)[-1] != entry["sha256"]:
        return {**result, "status": "key_mismatch"}
    url = got.get("url")
    if not isinstance(url, str) or not url:
        raise ToolError(f"the broker's get answer for {entry['sha256']} carries no URL")
    sha, size = _fetch_hash(url)
    if sha != entry["sha256"]:
        return {**result, "status": "hash_mismatch", "observed_sha256": sha}
    if size != entry["size"]:
        return {**result, "status": "size_mismatch", "observed_size": size}
    return {**result, "status": "ok"}


def verify(paths: list[str], env=None) -> int:
    env = os.environ if env is None else env
    base = env.get(ENV_BROKER)
    if not base:
        raise ToolError(f"no artifact broker configured: set ${ENV_BROKER}. Hash "
                        "verification needs the broker; this is not a pass")
    broker = Broker(base)
    loaded = []
    for path in paths:
        try:
            with open(path, encoding="utf-8") as fh:
                manifest = json.load(fh)
        except (OSError, ValueError) as exc:
            print(f"FAIL: {path}: unreadable manifest: {exc}", file=sys.stderr)
            return EXIT_INVALID
        problems = manifest_problems(manifest)
        if problems:
            print(f"FAIL: {path}: " + "; ".join(problems), file=sys.stderr)
            return EXIT_INVALID
        loaded.append((path, manifest))
    failed = 0
    for path, manifest in loaded:
        for entry in manifest["entries"]:
            r = verify_entry(broker, entry)
            print(f"{r['status']:<14} {r['sha256']}  {r.get('name') or ''}")
            failed += r["status"] != "ok"
    total = sum(len(m["entries"]) for _, m in loaded)
    if failed:
        print(f"FAIL: {failed} of {total} stored object(s) missing or mismatched",
              file=sys.stderr)
        return EXIT_FAILED
    print(f"OK: {total} stored object(s) fetched and re-hashed; all match")
    return EXIT_OK


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="schema + no-committed-blob guard for a tree")
    c.add_argument("--tree", required=True, help="commit or tree (e.g. HEAD)")
    c.add_argument("--repo", default=".", help="repository path (default .)")
    v = sub.add_parser("verify", help="fetch through the broker and re-hash")
    v.add_argument("manifests", nargs="+", metavar="MANIFEST")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "check":
            return check(args.repo, args.tree)
        return verify(args.manifests)
    except ToolError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
