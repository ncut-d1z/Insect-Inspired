"""Read back RUN-0019's queue from the archived cursor and new transactions."""
import argparse
from collections import Counter
import hashlib
import json
import subprocess

from run15_resume import encoded
from run18_resume import restore as restore_previous
from run19_frontier import CP, RUN, STATE
from search_run11_bibliography import ROOT


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def at(revision, path):
    return git("show", f"{revision}:{path}")


def inherited_queue(state):
    base = state["start_commit_sha"]
    receipt = at(base, state["start_sync_receipt"])
    if hashlib.sha256(receipt).hexdigest() != state["start_sync_receipt_sha256"]:
        raise ValueError("Archived checkpoint receipt changed")
    archive = json.loads(receipt)
    index, pending = restore_previous(base)
    if (archive["validation_state"] != "paused_budget"
            or archive["frontier_worklist_sha256"] != index["worklist_sha256"]
            or archive["canonical_parent_cursor"] != state["initial_parent_cursor"]
            or archive["next_parent"] != index["next_parent"]):
        raise ValueError("Archived checkpoint cursor differs from the inherited queue")
    return index, pending


def restore(revision):
    state = json.loads(at(revision, STATE.relative_to(ROOT).as_posix()))
    previous, base_pending = inherited_queue(state)
    return restore_batches(revision, state, previous, base_pending,
                           RUN, CP, "sha256-bound-run18-continuation-v1")


def restore_batches(revision, state, previous, base_pending, run_id, checkpoint, index_format):
    initial = state["initial_parent_cursor"]
    cursor = initial
    appended, slices, added = [], [], Counter()
    files = git("ls-tree", "-r", "--name-only", revision, "--",
                f"temp/reports/{run_id}-canonical").decode().splitlines()
    # Git sorts lexically, so 100097 precedes 99073 across the digit boundary.
    files.sort(key=lambda path: int(path.rsplit("/", 1)[-1].split("-", 1)[0]))
    for path in files:
        raw = at(revision, path)
        batch = json.loads(raw)
        stop = batch["next_index"]
        expected = base_pending[cursor-initial:stop-initial]
        if (batch["run_id"] != run_id or batch["starting_index"] != cursor or stop <= cursor
                or len(expected) != stop-cursor
                or [row["task_id"] for row in batch["coverage"]] != [row["task_id"] for row in expected]):
            raise ValueError(f"Noncontiguous cohort {path}")
        new = batch["discovered_worklist"]
        appended.extend(new)
        slices.append(dict(path=path, sha256=hashlib.sha256(raw).hexdigest(), count=len(new)))
        added.update(batch["added_counts"])
        cursor = stop
    pending = sorted([*base_pending[cursor-initial:], *appended], key=lambda row: row["depth"])
    if any(len({row[key] for row in pending}) != len(pending) for key in ("work_id", "task_id")):
        raise ValueError("Duplicate pending Work or task")
    queue_hash = hashlib.sha256()
    for row in pending:
        queue_hash.update(encoded(row) + b"\n")
    return dict(format=index_format, run_id=run_id, checkpoint_id=checkpoint,
                base_commit=state["start_commit_sha"], base_worklist_sha256=previous["worklist_sha256"],
                source_frontier=state["source_frontier"], source_frontier_sha256=state["source_frontier_sha256"],
                initial_parent_cursor=initial, canonical_parent_cursor=cursor, canonical_parents=cursor-initial,
                continuing_task_count=len(pending), appended_queues=slices, worklist_sha256=queue_hash.hexdigest(),
                next_parent=pending[0] if pending else None, run_added_counts=added), pending


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revision")
    args = parser.parse_args()
    index, _ = restore(args.revision)
    print(encoded(index).decode())
