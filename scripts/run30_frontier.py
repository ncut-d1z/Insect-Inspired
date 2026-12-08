"""Continue ordered bibliography cohorts from the archived RUN-0029 frontier."""
import argparse
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json

import run16_frontier as driver
from run19_resume import at
from run29_frontier import Canonical as PreviousCanonical
from search_run11_bibliography import ROOT, TEMP, digest, read, request, write

RUN = "RUN-0030"
CP = "CP-0032"
STATE = TEMP / "runs" / f"{RUN}.json"
ARCHIVE = "temp/validation/cp31-partial-validation.json"
IDENTITIES = "Q-RUN30-ID-"
PREVIOUS_IDENTITIES = "Q-RUN29-ID-"


def query(key, *args, **kwargs):
    return request(key, *args, run_id=RUN, checkpoint=CP, **kwargs)


class Canonical(PreviousCanonical):
    checkpoint = CP
    id_prefix = "R30"
    metadata_prefixes = (*PreviousCanonical.metadata_prefixes, IDENTITIES)

    @classmethod
    def metadata_files(cls, prefix):
        if prefix == PREVIOUS_IDENTITIES:
            return sorted(driver.committed(prefix))
        return super().metadata_files(prefix)


def start(revision, launch):
    from run29_resume import restore
    from run30_resume import restore as restore_current

    archive_raw = at(revision, ARCHIVE)
    archive = json.loads(archive_raw)
    pause_raw = at(revision, archive["pause_record"])
    assert sha256(pause_raw).hexdigest() == archive["pause_record_sha256"]
    pause = json.loads(pause_raw)
    previous = json.loads(at(revision, "temp/runs/RUN-0029.json"))
    assert archive["validation_state"] == previous["status"] == "paused_budget"
    assert pause["pending_cohort"] is None
    assert datetime.fromisoformat(launch) >= datetime.fromisoformat(archive["archived_at_utc"])
    frontier_raw = at(revision, archive["frontier_path"])
    assert sha256(frontier_raw).hexdigest() == archive["frontier_index_sha256"]
    index, _ = restore(revision)
    assert index == json.loads(frontier_raw)
    cursor = archive["canonical_parent_cursor"]
    assert cursor == index["canonical_parent_cursor"] == archive["source_parent_cursor"]
    assert index["next_parent"] == archive["next_parent"]
    state = {k: previous[k] for k in ("scope_id", "budget", "source_frontier", "source_frontier_sha256",
                                     "queue_count", "parents_per_batch", "research_cutoff_at_utc",
                                     "read_scope", "source_limits")}
    state.update(run_id=RUN, target_checkpoint_id=CP, start_checkpoint_id=archive["last_valid_checkpoint"],
                 operational_start_checkpoint_id=archive["checkpoint_id"], start_commit_sha=revision,
                 start_sync_receipt=ARCHIVE, start_sync_receipt_sha256=sha256(archive_raw).hexdigest(),
                 started_at_utc=launch, status="active", closure=False, budget_inherited_from="RUN-0029",
                 initial_parent_cursor=cursor, canonical_parent_cursor=cursor, source_parent_cursor=cursor,
                 baseline_counts=archive["counts"], external_requests_used=0, manual_review_items_used=0,
                 next_parent=index["next_parent"], next_backward_count=index["continuing_task_count"],
                 next_backward_frontier=f"temp/reports/{RUN}-next-frontier.json")
    current, _ = restore_current(revision, state=state)
    assert current["next_parent"] == index["next_parent"] and current["worklist_sha256"] == index["worklist_sha256"]
    write(STATE, state)
    write(ROOT / state["next_backward_frontier"], current)
    return state


def execute(mode, cursor, **review):
    from run30_resume import inherited_queue

    state = read(STATE)
    if state["status"] != "active" or state["canonical_parent_cursor"] != cursor:
        raise ValueError(f"Use the current cursor of the active {RUN}")
    deadline = datetime.fromisoformat(state["started_at_utc"]) + timedelta(hours=state["budget"]["wall_clock_hours"])
    if datetime.now(timezone.utc) >= deadline:
        raise ValueError(f"{RUN} reached its wall-clock budget")
    frontier = ROOT / state["source_frontier"]
    assert digest(frontier) == state["source_frontier_sha256"]
    queue = read(frontier)["worklist"]
    _, pending = inherited_queue(state)
    initial = state["initial_parent_cursor"]
    end = min(cursor + state["parents_per_batch"], state["queue_count"])
    if cursor < initial or end <= cursor or pending[cursor-initial:end-initial] != queue[cursor:end]:
        raise ValueError("Original source cohort differs from the restored continuation")
    driver.RUN, driver.CP, driver.STATE = RUN, CP, STATE
    driver.REPORTS = TEMP / "reports" / f"{RUN}-batches"
    driver.PLANS = TEMP / "reports" / f"{RUN}-identities"
    driver.TRANSACTIONS = TEMP / "reports" / f"{RUN}-canonical"
    driver.IDENTITIES, driver.Canonical = IDENTITIES, Canonical
    previous_report = None
    if mode == "source" and cursor == initial:
        previous_report = TEMP / "reports" / "RUN-0029-batches" / f"{driver.label(initial-128, initial)}.json"
    driver.execute(mode, cursor, previous_report=previous_report, **review)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("start", "source", "plan", "hydrate", "register"))
    parser.add_argument("cursor_or_revision")
    parser.add_argument("--launched-at")
    parser.add_argument("--focal-name")
    parser.add_argument("--version-round")
    args = parser.parse_args()
    if args.mode == "start":
        if not args.launched_at:
            parser.error("start requires the actual launch time")
        state = start(args.cursor_or_revision, args.launched_at)
        print(state["run_id"], state["next_parent"]["task_id"], state["next_backward_count"], flush=True)
    else:
        execute(args.mode, int(args.cursor_or_revision), focal_name=args.focal_name,
                version_round=args.version_round)
