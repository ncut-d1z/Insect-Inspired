"""Reconstruct the CP17 queue with RUN-0016 canonical cohorts applied."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import subprocess

from run15_resume import encoded, materialize_index
from run16_frontier import CP, RUN, STATE, TRANSACTIONS
from search_run11_bibliography import ROOT


def restore(revision):
    def get(path):
        return subprocess.check_output(["git", "show", f"{revision}:{path}"], cwd=ROOT)

    state = json.loads(get(STATE.relative_to(ROOT).as_posix()))
    prefix_raw = get(state["source_frontier"])
    if hashlib.sha256(prefix_raw).hexdigest() != state["source_frontier_sha256"]:
        raise ValueError("Changed launch frontier")
    prefix = json.loads(prefix_raw)
    base = get(prefix["parent_index"])
    if hashlib.sha256(base).hexdigest() != prefix["parent_index_sha256"]:
        raise ValueError("Changed CP17 frontier index")
    original = materialize_index(json.loads(base), get)
    if original[:len(prefix["worklist"])] != prefix["worklist"]:
        raise ValueError("Launch prefix differs from the recovered frontier")
    directory = TRANSACTIONS.relative_to(ROOT).as_posix()
    paths = subprocess.check_output(
        ["git", "ls-tree", "-r", "--name-only", revision, "--", directory], cwd=ROOT, text=True
    ).splitlines()
    appended, sources, totals = [], [], Counter()
    cursor = 0
    for path in sorted(paths):
        raw = get(path)
        batch = json.loads(raw)
        end = batch["next_index"]
        if (batch["run_id"] != RUN or batch["starting_index"] != cursor or
                [r["task_id"] for r in batch["coverage"]] !=
                [r["task_id"] for r in original[cursor:end]]):
            raise ValueError(f"Noncontiguous canonical cohort {path}")
        rows = batch["discovered_worklist"]
        appended.extend(rows)
        sources.append(dict(path=path, sha256=hashlib.sha256(raw).hexdigest(), count=len(rows)))
        totals.update(batch["added_counts"])
        cursor = end
    pending = sorted([*original[cursor:], *appended], key=lambda row: row["depth"])
    if len(pending) != len({r["work_id"] for r in pending}) or len(pending) != len({r["task_id"] for r in pending}):
        raise ValueError("Duplicate pending work or task")
    checksum = hashlib.sha256()
    for row in pending:
        checksum.update(encoded(row) + b"\n")
    index = dict(format="sha256-bound-cp17-continuation-v1", run_id=RUN, checkpoint_id=CP,
                 parent_index=prefix["parent_index"], parent_index_sha256=prefix["parent_index_sha256"],
                 canonical_parents=cursor, appended_queues=sources, continuing_task_count=len(pending),
                 worklist_sha256=checksum.hexdigest(), next_parent=pending[0] if pending else None,
                 run_added_counts=totals)
    return index, pending


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revision")
    parser.add_argument("--materialize", type=Path)
    args = parser.parse_args()
    index, pending = restore(args.revision)
    if args.materialize:
        with args.materialize.open("xb") as destination:
            destination.write(encoded({**index, "worklist": pending}) + b"\n")
    print(encoded(index).decode())
