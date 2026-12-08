"""Register the archived RUN-0027 cohort and continue its ordered queue."""
import argparse
from hashlib import sha256
from datetime import datetime, timedelta, timezone

import run16_frontier as driver
from run27_frontier import Canonical as PreviousCanonical
from run10_reference_records import token
from search_run11_bibliography import ROOT, TEMP, digest, read, request, write

RUN, CP = "RUN-0028", "CP-0030"
STATE = TEMP / "runs" / f"{RUN}.json"
ARCHIVE = TEMP / "validation/cp29-partial-validation.json"
PREVIOUS_IDENTITIES = "Q-RUN27-ID-"
IDENTITIES = "Q-RUN28-ID-"
SOURCE_CODES = {"crossref": "CR", "europepmc": "EP", "openalex": "OA"}


def query(key, *args, **kwargs):
    return request(key, *args, run_id=RUN, checkpoint=CP, **kwargs)


class Canonical(PreviousCanonical):
    checkpoint = CP
    id_prefix = "R28"
    metadata_prefixes = (*PreviousCanonical.metadata_prefixes, IDENTITIES)

    @classmethod
    def metadata_files(cls, prefix):
        if prefix == PREVIOUS_IDENTITIES:
            return sorted(driver.committed(prefix))
        return super().metadata_files(prefix)


def start(revision, launch):
    from run19_resume import at
    from run27_resume import restore

    archive = read(ARCHIVE)
    previous = read(TEMP / "runs/RUN-0027.json")
    pause_path = ROOT / archive["pause_record"]
    pause = read(pause_path)
    index, pending = restore(revision)
    assert archive["validation_state"] == previous["status"] == "paused_budget"
    assert datetime.fromisoformat(launch) >= datetime.fromisoformat(archive["archived_at_utc"])
    assert archive["pause_record_sha256"] == digest(pause_path)
    assert index == read(ROOT / archive["frontier_path"])
    for path in (ARCHIVE, pause_path, TEMP / "runs/RUN-0027.json"):
        assert path.read_bytes() == at(revision, path.relative_to(ROOT).as_posix())
    for name, checksum in pause["input_receipts"].items():
        assert sha256(at(archive["examined_commit"], name)).hexdigest() == checksum, name
        if name != "temp/runs/RUN-0027.json":
            assert digest(ROOT / name) == checksum, name
    batch = pause["pending_cohort"]
    first, end = batch["starting_index"], batch["next_index"]
    frontier = ROOT / previous["source_frontier"]
    assert digest(frontier) == previous["source_frontier_sha256"]
    assert index["canonical_parent_cursor"] == first and archive["source_parent_cursor"] == end
    assert pending[:end - first] == read(frontier)["worklist"][first:end]
    assert batch["canonical_registration_status"] == "ready_from_saved_evidence"
    state = {k: previous[k] for k in ("scope_id", "budget", "source_frontier", "source_frontier_sha256",
                                     "queue_count", "parents_per_batch", "research_cutoff_at_utc",
                                     "read_scope", "source_limits")}
    state.update(run_id=RUN, target_checkpoint_id=CP, start_checkpoint_id=archive["last_valid_checkpoint"],
                 operational_start_checkpoint_id=archive["checkpoint_id"], start_commit_sha=revision,
                 start_sync_receipt=ARCHIVE.relative_to(ROOT).as_posix(), start_sync_receipt_sha256=digest(ARCHIVE),
                 started_at_utc=launch, status="active", closure=False, budget_inherited_from="RUN-0027",
                 initial_parent_cursor=first, canonical_parent_cursor=first, source_parent_cursor=end,
                 baseline_counts=archive["counts"], external_requests_used=0, manual_review_items_used=0,
                 next_parent=index["next_parent"], next_backward_count=index["continuing_task_count"],
                 next_backward_frontier=f"temp/reports/{RUN}-next-frontier.json")
    assert not STATE.exists()
    write(STATE, state)
    return state


def saved_cohort(state):
    archive_path = ROOT / state["start_sync_receipt"]
    assert digest(archive_path) == state["start_sync_receipt_sha256"]
    archive = read(archive_path)
    pause_path = ROOT / archive["pause_record"]
    assert digest(pause_path) == archive["pause_record_sha256"]
    pause = read(pause_path)
    batch = pause["pending_cohort"]
    for field in ("source_report", "identity_plan", "version_review", "focal_review"):
        name = batch[field]
        assert digest(ROOT / name) == pause["input_receipts"][name], name
    return batch


def register_saved(state, queue, batch):
    first, end = batch["starting_index"], batch["next_index"]
    assert first == state["initial_parent_cursor"] and end == state["source_parent_cursor"]
    cohort = batch["cohort"]
    plan = read(ROOT / batch["identity_plan"])
    reused = []
    for offset, (group, saved) in enumerate(zip(plan["groups"], batch["groups"], strict=True)):
        source = group["provider"]
        assert saved["plan_offset"] == offset and saved["source_id"] == source
        key = f"{PREVIOUS_IDENTITIES}{cohort}-{SOURCE_CODES[source]}-{token(*group['ids'])}"
        success = False
        for row in saved["receipts"]:
            path = ROOT / row["path"]
            data = read(path)
            assert path.stem.startswith(key + "-A") and digest(path) == row["sha256"]
            assert data["owners"] == group["owners"] and data["source_id"] == source
            success |= data["status"] == "success"
            reused.append(path)
        assert saved["status"] == "receipt_success" and success
    driver.REPORTS = (ROOT / batch["source_report"]).parent
    driver.PLANS = (ROOT / batch["identity_plan"]).parent
    driver.register(first, end, STATE, state["source_frontier"], queue, initial_cursor=first,
                    inherited_identity_receipts=reused, focal_name="visual-cortex-and-gaze",
                    inherited_reviews={"focal": ROOT / batch["focal_review"],
                                       "versions": ROOT / batch["version_review"]})


def execute(mode, cursor, **review):
    from run28_resume import inherited_queue

    state = read(STATE)
    if state["status"] != "active" or state["canonical_parent_cursor"] != cursor:
        raise ValueError("Use the current cursor of the active RUN-0028")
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
    if cursor == initial:
        if mode != "register":
            raise ValueError("The initial cohort already has complete source and identity receipts")
        register_saved(state, queue, saved_cohort(state))
        return
    previous_report = None
    if mode == "source" and cursor == initial + state["parents_per_batch"]:
        previous_report = ROOT / saved_cohort(state)["source_report"]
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
