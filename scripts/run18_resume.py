"""Reconstruct RUN-0018's ordered continuation from the archived queue and Git transactions."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import subprocess

from run15_resume import encoded
from run17_resume import restore as restore_previous
from run18_frontier import CP, RUN, STATE, TEMP


def restore(revision):
    root = TEMP.parent

    def get(path):
        return subprocess.check_output(["git", "show", f"{revision}:{path}"], cwd=root)

    state = json.loads(get(STATE.relative_to(root).as_posix()))
    previous, base_pending = restore_previous(state["start_commit_sha"])
    initial = state["initial_parent_cursor"]
    assert previous["canonical_parents"] == initial
    source = get(state["source_frontier"])
    assert hashlib.sha256(source).hexdigest() == state["source_frontier_sha256"]
    original = json.loads(source)["worklist"]
    directory = f"temp/reports/{RUN}-canonical"
    files = subprocess.check_output(["git", "ls-tree", "-r", "--name-only", revision, "--", directory],
                                    cwd=root, text=True).splitlines()
    cursor = initial
    appended, slices, added = [], [], Counter()
    for path in files:
        raw = get(path)
        batch = json.loads(raw)
        stop = batch["next_index"]
        expected = original[cursor:stop]
        if (batch["run_id"] != RUN or batch["starting_index"] != cursor
                or expected != base_pending[cursor-initial:stop-initial]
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
    return dict(format="sha256-bound-run17-continuation-v1", run_id=RUN, checkpoint_id=CP,
                base_commit=state["start_commit_sha"], base_worklist_sha256=previous["worklist_sha256"],
                source_frontier=state["source_frontier"], source_frontier_sha256=state["source_frontier_sha256"],
                initial_parent_cursor=initial, canonical_parent_cursor=cursor, canonical_parents=cursor-initial,
                continuing_task_count=len(pending), appended_queues=slices, worklist_sha256=queue_hash.hexdigest(),
                next_parent=pending[0] if pending else None, run_added_counts=added), pending


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revision")
    parser.add_argument("--materialize", type=Path)
    args = parser.parse_args()
    index, pending = restore(args.revision)
    if args.materialize:
        with args.materialize.open("xb") as f:
            f.write(encoded({**index, "worklist": pending}) + b"\n")
    print(encoded(index).decode())
