"""Reconstruct RUN-0025's queue from the CP-0026 archive and new transactions."""
import argparse
from hashlib import sha256
import json

from run15_resume import encoded
from run19_resume import at, restore_batches
from run24_resume import restore as restore_previous
from run25_frontier import CP, RUN, STATE
from search_run11_bibliography import ROOT


def inherited_queue(state):
    base = state["start_commit_sha"]
    receipt = at(base, state["start_sync_receipt"])
    if sha256(receipt).hexdigest() != state["start_sync_receipt_sha256"]:
        raise ValueError("Archived checkpoint receipt changed")
    archive = json.loads(receipt)
    index, pending = restore_previous(base)
    if (archive["validation_state"] != "paused_budget"
            or archive["frontier_worklist_sha256"] != index["worklist_sha256"]
            or archive["canonical_parent_cursor"] != state["initial_parent_cursor"]
            or archive["next_parent"] != index["next_parent"]):
        raise ValueError("Archived checkpoint cursor differs from the inherited queue")
    return index, pending


def restore(revision, *, state=None):
    if state is None:
        state = json.loads(at(revision, STATE.relative_to(ROOT).as_posix()))
    previous, base_pending = inherited_queue(state)
    return restore_batches(revision, state, previous, base_pending, RUN, CP,
                           "sha256-bound-run24-continuation-v1")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revision")
    args = parser.parse_args()
    index, _ = restore(args.revision)
    print(encoded(index).decode())
