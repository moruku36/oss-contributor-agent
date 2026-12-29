"""Contract for oss/handoff.py: a local handoff of already filtered candidates.

All data is synthetic. The issuer and the writer share an ephemeral HMAC key;
the reader gets only the database path. Nothing here isolates OS processes.
"""

import hashlib
import importlib.util
import os
import sqlite3
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest import mock

IMPLEMENTATION = Path(__file__).resolve().parent / "handoff.py"
# Trusted ranking, deliberately not in alphabetical order.
RANKED = ("octo/zeta#7", "octo/alpha#3")


class HandoffTest(unittest.TestCase):
    def setUp(self):
        self.assertTrue(IMPLEMENTATION.is_file(), "oss/handoff.py is missing")
        spec = importlib.util.spec_from_file_location("handoff", IMPLEMENTATION)
        self.handoff = importlib.util.module_from_spec(spec)
        sys.modules["handoff"] = self.handoff
        self.addCleanup(sys.modules.pop, "handoff", None)
        spec.loader.exec_module(self.handoff)

        temp = tempfile.TemporaryDirectory(prefix="handoff-")
        self.addCleanup(temp.cleanup)
        self.db = Path(temp.name) / "handoff.sqlite3"
        self.key = os.urandom(32)

    def open_writer(self):
        writer = self.handoff.Writer(self.db, self.key)
        self.addCleanup(writer.close)
        return writer

    def sealed(self, slot, candidates=RANKED, collection_ok=True):
        context = self.handoff.Context(
            generation="gen-1", slot=slot, run=f"run-{slot}", witness=os.urandom(32)
        )
        return context, self.handoff.seal(self.key, context, candidates, collection_ok)

    def rejects(self, reason):
        return self.assertRaisesRegex(self.handoff.Rejected, f"^{reason}$")

    def reserve_draft(self, writer):
        """Fill slots 0 and 1, then reserve the first draft slot."""
        for slot in (0, 1):
            writer.reserve(*self.sealed(slot))
        context, envelope = self.sealed(2)
        writer.reserve(context, envelope)
        return context, envelope

    def test_slots_have_distinct_modes_and_outcomes(self):
        with self.assertRaises(sqlite3.OperationalError):
            self.handoff.inspect(self.db)
        self.assertFalse(self.db.exists(), "the reader must not create a database")

        writer = self.open_writer()
        context, envelope = self.reserve_draft(writer)
        with self.rejects("pending"):
            writer.reserve(*self.sealed(3))
        writer.reconcile(("D",), context, hashlib.sha256(envelope).hexdigest())
        writer.reserve(*self.sealed(3, candidates=()))
        # Even a partial list must not be used after a failed collection.
        writer.reserve(*self.sealed(4, collection_ok=False))

        with mock.patch("sqlite3.connect", wraps=sqlite3.connect) as connect:
            rows = self.handoff.inspect(self.db)
        self.assertIn("mode=ro", connect.call_args.args[0])
        self.assertIs(connect.call_args.kwargs["uri"], True)
        fields = ("slot", "mode", "outcome", "selected", "state")
        self.assertEqual(
            [tuple(row[field] for field in fields) for row in rows],
            [
                (0, "record", "candidates", None, "done"),
                (1, "report", "candidates", None, "done"),
                (2, "local-draft", "candidates", RANKED[0], "done"),
                (3, "report", "empty", None, "done"),
                (4, "local-draft", "failed", None, "done"),
            ],
        )
        self.assertEqual(tuple(rows[1]["candidates"]), RANKED)

        stored = b"".join(path.read_bytes() for path in self.db.parent.iterdir())
        for secret in (self.key, context.witness):
            self.assertNotIn(secret, stored)
            self.assertNotIn(secret.hex().encode(), stored)

    def test_altered_input_and_wrong_context_reserve_nothing(self):
        writer = self.open_writer()
        context, envelope = self.sealed(0)
        altered = envelope.replace(b"octo/zeta#7", b"octo/evil#7")
        self.assertNotEqual(altered, envelope)
        foreign = self.handoff.seal(os.urandom(32), context, RANKED, True)
        for forged in (altered, foreign):
            with self.rejects("signature"):
                writer.reserve(context, forged)
        for change in (
            {"witness": os.urandom(32)},
            {"run": "run-other"},
            {"slot": 1},
            {"generation": "gen-2"},
        ):
            with self.rejects("context"):
                writer.reserve(context._replace(**change), envelope)
        self.assertEqual(self.handoff.inspect(self.db), [])

        writer.reserve(context, envelope)
        self.assertEqual(len(self.handoff.inspect(self.db)), 1)

    def test_restart_recovers_only_from_exact_completion_evidence(self):
        writer = self.open_writer()
        context, envelope = self.reserve_draft(writer)
        digest = hashlib.sha256(envelope).hexdigest()
        writer.close()

        writer = self.open_writer()
        before = self.handoff.inspect(self.db)
        self.assertEqual(before[2]["state"], "reserved")
        with self.rejects("duplicate"):
            writer.reserve(context, envelope)
        with self.rejects("pending"):
            writer.reserve(*self.sealed(3))
        writer.reconcile(("H",), context, digest)
        writer.reconcile(("N",), context, digest)
        with self.rejects("verdict"):
            writer.reconcile(("X",), context, digest)
        for change in ({"run": "run-other"}, {"witness": os.urandom(32)}):
            with self.rejects("binding"):
                writer.reconcile(("D",), context._replace(**change), digest)
        with self.rejects("digest"):
            writer.reconcile(("D",), context, "0" * 64)
        self.assertEqual(self.handoff.inspect(self.db), before)

        # Completion changes the state and nothing else, exactly once.
        writer.reconcile(("D",), context, digest)
        after = [*before[:2], {**before[2], "state": "done"}]
        self.assertEqual(self.handoff.inspect(self.db), after)
        with self.rejects("state"):
            writer.reconcile(("D",), context, digest)
        with self.rejects("duplicate"):
            writer.reserve(context, envelope)
        self.assertEqual(self.handoff.inspect(self.db), after)

    def test_racing_writers_reserve_a_slot_once(self):
        writer = self.open_writer()
        for slot in (0, 1):
            writer.reserve(*self.sealed(slot))
        context, first = self.sealed(2)
        conflicting = self.handoff.seal(self.key, context, RANKED[::-1], True)
        barrier = threading.Barrier(2, timeout=10)

        def compete(envelope):
            with closing(self.handoff.Writer(self.db, self.key)) as rival:
                barrier.wait()
                try:
                    rival.reserve(context, envelope)
                except self.handoff.Rejected as error:
                    return str(error)
                return "won"

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(compete, (first, conflicting)))
        self.assertEqual(sorted(results), ["duplicate", "won"])

        rows = self.handoff.inspect(self.db)
        self.assertEqual([row["slot"] for row in rows], [0, 1, 2])
        self.assertEqual(rows[2]["selected"], RANKED[results.index("won")])
        for envelope in (first, conflicting):
            with self.rejects("duplicate"):
                writer.reserve(context, envelope)
        self.assertEqual(self.handoff.inspect(self.db), rows)


if __name__ == "__main__":
    unittest.main()
