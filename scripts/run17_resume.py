"""Reconstruct RUN-0017's ordered continuation from a Git revision."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import subprocess

from run15_resume import encoded
from run17_frontier import CP, RUN, STATE, TEMP


def restore(revision):
    root = TEMP.parent

    def get(path):
        return subprocess.check_output(["git", "show", f"{revision}:{path}"], cwd=root)

    state = json.loads(get(STATE.relative_to(root).as_posix()))
    source = get(state["source_frontier"])
    if hashlib.sha256(source).hexdigest() != state["source_frontier_sha256"]:
        raise ValueError("Launch queue hash differs")
    launch = json.loads(source)
    original = launch["worklist"]
    original_hash = hashlib.sha256()
    for row in original:
        original_hash.update(encoded(row) + b"\n")
    parent_bytes = get(launch["parent_index"])
    parent = json.loads(parent_bytes)
    if (hashlib.sha256(parent_bytes).hexdigest() != launch["parent_index_sha256"]
            or original_hash.hexdigest() != parent["worklist_sha256"]
            or (original[0] if original else None) != parent["next_parent"]
            or len(original) != parent["continuing_task_count"] or len(original) != state["queue_count"]):
        raise ValueError("Launch queue differs from CP18 continuation")
    directory = f"temp/reports/{RUN}-canonical"
    files = subprocess.check_output(["git", "ls-tree", "-r", "--name-only", revision, "--", directory],
                                    cwd=root, text=True).splitlines()
    cursor = 0
    appended, slices, added = [], [], Counter()
    for path in files:
        raw = get(path)
        batch = json.loads(raw)
        stop = batch["next_index"]
        if (batch["run_id"] != RUN or batch["starting_index"] != cursor
                or [row["task_id"] for row in batch["coverage"]]
                != [row["task_id"] for row in original[cursor:stop]]):
            raise ValueError(f"Noncontiguous cohort {path}")
        new = batch["discovered_worklist"]
        appended.extend(new)
        slices.append(dict(path=path, sha256=hashlib.sha256(raw).hexdigest(), count=len(new)))
        added.update(batch["added_counts"])
        cursor = stop
    pending = sorted([*original[cursor:], *appended], key=lambda row: row["depth"])
    if any(len({row[key] for row in pending}) != len(pending) for key in ("work_id", "task_id")):
        raise ValueError("Duplicate pending Work or task")
    queue_hash = hashlib.sha256()
    for row in pending:
        queue_hash.update(encoded(row) + b"\n")
    index = dict(format="sha256-bound-cp18-continuation-v1", run_id=RUN, checkpoint_id=CP,
                 source_frontier=state["source_frontier"], source_frontier_sha256=state["source_frontier_sha256"],
                 canonical_parents=cursor, appended_queues=slices, continuing_task_count=len(pending),
                 worklist_sha256=queue_hash.hexdigest(), next_parent=pending[0] if pending else None,
                 run_added_counts=added)
    return index, pending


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
