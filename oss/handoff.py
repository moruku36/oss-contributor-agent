"""Local, single-writer handoff of already filtered candidates.

Usage (synthetic key and data, new database file, run from this directory):
    import os
    from contextlib import closing
    from handoff import Context, Writer, inspect, seal

    key = os.urandom(32)  # shared by the issuer and the writer only
    context = Context("gen-1", 0, "run-0", os.urandom(32))
    envelope = seal(key, context, ["owner/repo#1"], collection_ok=True)  # issuer
    with closing(Writer("handoff.sqlite3", key)) as writer:
        writer.reserve(context, envelope)  # "done": slot 0 only records
    print(inspect("handoff.sqlite3"))      # reader: needs only the path

Slot 0 is already done, so there is nothing to reconcile. When a later slot returns
"reserved" (slot 2 at the earliest, after slot 1), hold its context and the SHA256
hex digest of its envelope separately from the database. Once a trusted operator's
receipt confirms that this exact handoff completed, reopen a Writer with the same
key and close the slot once:
    writer.reconcile(("D",), held_context, held_digest)

Slot 0 only records, odd slots only report, and even slots from 2 select the first
candidate for a LOCAL draft. Only a selected draft stays "reserved", and it blocks
every later slot until a trusted operator reconciles it: H (hold) and N (no
evidence) change nothing, D marks it done once.

Limits:
- D attests only that the handoff completed. It doesn't show that a draft was
  created, and it grants no permission. Nothing here drafts, sends or publishes.
- The issuer and the writer share one key, so a signature can't tell them apart.
- To recover after a restart, keep the key, the context (with its witness) and the
  envelope digest outside the database. Without them a reservation stays blocked.
- There is no OS isolation or sandbox. Anyone who can write the database file can
  change it; mode=ro only stops this reader from writing. The database holds keyed
  tags, which inspect() doesn't return, but never the key or the witness.
"""

import hashlib
import hmac
import json
import re
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from typing import NamedTuple

DOMAIN = b"oss-handoff/v1/"
MAX_SLOT = 1_000_000
MAX_CANDIDATES = 100
MAX_ENVELOPE_BYTES = 32 * 1024
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
CANDIDATE = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/(?!\.{1,2}#)[A-Za-z0-9._-]{1,100}#[1-9][0-9]{0,9}"
)
DIGEST = re.compile(r"[0-9a-f]{64}")
PUBLIC = "generation, slot, run, mode, outcome, candidates, selected, state"
SCHEMA = (
    """CREATE TABLE IF NOT EXISTS handoff (
        id INTEGER PRIMARY KEY,
        generation TEXT NOT NULL, slot INTEGER NOT NULL, run TEXT NOT NULL,
        mode TEXT NOT NULL, outcome TEXT NOT NULL, candidates TEXT NOT NULL,
        selected TEXT, state TEXT NOT NULL CHECK (state IN ('reserved', 'done')),
        digest_tag TEXT NOT NULL, binding_tag TEXT NOT NULL,
        UNIQUE (generation, slot))""",
    """CREATE UNIQUE INDEX IF NOT EXISTS one_reserved
        ON handoff (state) WHERE state = 'reserved'""",
)


class Rejected(Exception):
    """Refused without any change. The message is a fixed reason code."""


class Context(NamedTuple):
    generation: str
    slot: int
    run: str
    witness: bytes


def _canonical(document):
    return json.dumps(document, sort_keys=True, separators=(",", ":")).encode()


def _tag(key, purpose, data):
    if type(key) is not bytes or len(key) < 32:
        raise Rejected("key")
    return hmac.new(key, DOMAIN + purpose + b"\0" + data, hashlib.sha256).hexdigest()


def _fields(context):
    """Validate a context and replace its witness with a digest."""
    if not (
        isinstance(context, Context)
        and all(type(name) is str and NAME.fullmatch(name)
                for name in (context.generation, context.run))
        and type(context.slot) is int and 0 <= context.slot <= MAX_SLOT
        and type(context.witness) is bytes and len(context.witness) == 32
    ):
        raise Rejected("context-invalid")
    return {"generation": context.generation, "slot": context.slot, "run": context.run,
            "witness_sha256": hashlib.sha256(context.witness).hexdigest()}


def _body(context, candidates, collection_ok):
    if not (
        type(collection_ok) is bool
        and type(candidates) in (list, tuple) and len(candidates) <= MAX_CANDIDATES
        and all(type(item) is str and CANDIDATE.fullmatch(item) for item in candidates)
        and len({item.lower() for item in candidates}) == len(candidates)
    ):
        raise Rejected("candidates-invalid")
    return {**_fields(context), "candidates": list(candidates),
            "collection_ok": collection_ok}


def seal(key, context, candidates, collection_ok):
    """Issuer: sign one slot's ranked candidates. Returns the envelope bytes."""
    body = _body(context, candidates, collection_ok)
    return _canonical({"body": body, "mac": _tag(key, b"envelope", _canonical(body))})


def _unseal(key, context, envelope):
    """Return (candidates, collection_ok) if signed for exactly this context."""
    if type(envelope) is not bytes or len(envelope) > MAX_ENVELOPE_BYTES:
        raise Rejected("envelope-invalid")
    try:
        document = json.loads(envelope)
        # Re-encoding must match, which also excludes duplicate keys.
        if _canonical(document) != envelope or set(document) != {"body", "mac"}:
            raise ValueError
        body, mac = document["body"], document["mac"]
        if type(body) is not dict or type(mac) is not str or not DIGEST.fullmatch(mac):
            raise ValueError
    except (ValueError, TypeError, RecursionError):
        raise Rejected("envelope-invalid") from None
    if not hmac.compare_digest(mac, _tag(key, b"envelope", _canonical(body))):
        raise Rejected("signature")
    candidates, collection_ok = body.get("candidates"), body.get("collection_ok")
    if _canonical(body) != _canonical(_body(context, candidates, collection_ok)):
        raise Rejected("context")
    return candidates, collection_ok


def _mode(slot):
    if slot == 0:
        return "record"
    return "report" if slot % 2 else "local-draft"


class Writer:
    """The only component that writes the database. Use from the opening thread."""

    def __init__(self, path, key):
        _tag(key, b"check", b"")
        self._key = key
        self._db = sqlite3.connect(str(path), timeout=10, isolation_level=None)
        try:
            with self._transaction():
                for statement in SCHEMA:
                    self._db.execute(statement)
        except BaseException:
            self._db.close()
            raise

    def close(self):
        self._db.close()

    @contextmanager
    def _transaction(self):
        self._db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self._db.execute("COMMIT")
        except BaseException:
            if self._db.in_transaction:
                self._db.execute("ROLLBACK")
            raise

    def _tags(self, context, digest):
        """Bind a reservation to this key, its full context and its envelope."""
        binding = _canonical({**_fields(context), "envelope_sha256": digest})
        return (_tag(self._key, b"digest", digest.encode()),
                _tag(self._key, b"binding", binding))

    def reserve(self, context, envelope):
        """Record the next slot once. Returns its state, "reserved" or "done"."""
        candidates, collection_ok = _unseal(self._key, context, envelope)
        mode = _mode(context.slot)
        if not collection_ok:
            outcome, candidates = "failed", []  # A partial list is never kept.
        else:
            outcome = "candidates" if candidates else "empty"
        selected = candidates[0] if mode == "local-draft" and candidates else None
        state = "reserved" if selected else "done"
        tags = self._tags(context, hashlib.sha256(envelope).hexdigest())

        with self._transaction():
            one = lambda sql, *values: self._db.execute(sql, values).fetchone()
            if one("SELECT 1 FROM handoff WHERE generation = ? AND slot = ?",
                   context.generation, context.slot):
                raise Rejected("duplicate")
            if one("SELECT 1 FROM handoff WHERE state = 'reserved'"):
                raise Rejected("pending")
            # Continue the latest generation, or start an unseen one at slot 0.
            last = one("SELECT generation, slot FROM handoff ORDER BY id DESC LIMIT 1")
            if context.slot != 0 and last != (context.generation, context.slot - 1):
                raise Rejected("sequence")
            self._db.execute(
                f"INSERT INTO handoff ({PUBLIC}, digest_tag, binding_tag)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (context.generation, context.slot, context.run, mode, outcome,
                 json.dumps(candidates), selected, state, *tags),
            )
        return state

    def reconcile(self, verdict, context, digest):
        """Apply an operator verdict: ("H",), ("N",) or ("D",)."""
        if verdict not in (("H",), ("N",), ("D",)):
            raise Rejected("verdict")
        if verdict != ("D",):
            return
        if type(digest) is not str or not DIGEST.fullmatch(digest):
            raise Rejected("digest")
        digest_tag, binding_tag = self._tags(context, digest)
        with self._transaction():
            row = self._db.execute(
                "SELECT id, state, digest_tag, binding_tag FROM handoff"
                " WHERE generation = ? AND slot = ?",
                (context.generation, context.slot),
            ).fetchone()
            if row is None:
                raise Rejected("unknown-slot")
            if row[1] != "reserved":
                raise Rejected("state")
            if not hmac.compare_digest(row[2], digest_tag):
                raise Rejected("digest")
            if not hmac.compare_digest(row[3], binding_tag):
                raise Rejected("binding")
            self._db.execute("UPDATE handoff SET state = 'done' WHERE id = ?", row[:1])


def inspect(path):
    """Reader: return every record, oldest first. Needs only the database path."""
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute(f"SELECT {PUBLIC} FROM handoff ORDER BY id").fetchall()
    return [{**dict(row), "candidates": json.loads(row["candidates"])} for row in rows]
