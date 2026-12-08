"""Continue the hash-bound incomplete RUN-0017 batch under a new request budget."""
import argparse
from functools import partial

import run16_frontier as driver
from run10_reference_records import request_identities, token
from run17_resume import restore
from search_run11_bibliography import ROOT, TEMP, digest, read, request, stamp, write

RUN, CP = "RUN-0018", "CP-0020"
STATE = TEMP / "runs" / f"{RUN}.json"
PREVIOUS_RECEIPT = TEMP / "validation/cp19-partial-validation.json"
PREVIOUS_IDENTITY_PREFIX = "Q-RUN17-ID-"
IDENTITY_PREFIX = "Q-RUN18-ID-"
SOURCE_CODES = {"crossref": "CR", "europepmc": "EP", "openalex": "OA"}


def query(key, *args, **kwargs):
    return request(key, *args, run_id=RUN, checkpoint=CP, **kwargs)


class Canonical(driver.Canonical):
    checkpoint = CP
    id_prefix = "R18"
    metadata_prefixes = (*driver.Canonical.metadata_prefixes, PREVIOUS_IDENTITY_PREFIX, IDENTITY_PREFIX)

    @classmethod
    def metadata_files(cls, prefix):
        if prefix == PREVIOUS_IDENTITY_PREFIX:
            return sorted(driver.committed(prefix))
        return super().metadata_files(prefix)


def start(revision):
    archive = read(PREVIOUS_RECEIPT)
    pause_path = ROOT / archive["pause_record"]
    pause = read(pause_path)
    previous = read(TEMP / "runs/RUN-0017.json")
    index, pending = restore(revision)
    assert archive["validation_state"] == previous["status"] == "paused_budget"
    assert archive["pause_record_sha256"] == digest(pause_path)
    assert index == read(ROOT / archive["frontier_path"])
    for name, checksum in pause["input_receipts"].items():
        assert digest(ROOT / name) == checksum, name
    batch = pause["pending_cohort"]
    first, end = batch["starting_index"], batch["next_index"]
    frontier = ROOT / previous["source_frontier"]
    assert digest(frontier) == previous["source_frontier_sha256"]
    assert index["canonical_parents"] == first and archive["source_parent_cursor"] == end
    assert pending[:end - first] == read(frontier)["worklist"][first:end]
    assert batch["identity_group_counts"] == {"receipt_success": 9, "not_requested": 10}
    state = {k: previous[k] for k in ("scope_id", "budget", "source_frontier", "source_frontier_sha256",
                                     "queue_count", "parents_per_batch", "research_cutoff_at_utc",
                                     "read_scope", "source_limits")}
    state.update(run_id=RUN, target_checkpoint_id=CP, start_checkpoint_id=archive["last_valid_checkpoint"],
                 operational_start_checkpoint_id=archive["checkpoint_id"], start_commit_sha=revision,
                 start_sync_receipt=PREVIOUS_RECEIPT.relative_to(ROOT).as_posix(), start_sync_receipt_sha256=digest(PREVIOUS_RECEIPT),
                 started_at_utc=stamp(), status="active", closure=False, budget_inherited_from="RUN-0017",
                 initial_parent_cursor=first, canonical_parent_cursor=first, source_parent_cursor=end,
                 baseline_counts=archive["counts"], external_requests_used=0, manual_review_items_used=0,
                 next_parent=index["next_parent"], next_backward_count=index["continuing_task_count"],
                 next_backward_frontier=f"temp/reports/{RUN}-next-frontier.json")
    write(STATE, state)
    return state


def configure():
    driver.RUN, driver.CP, driver.STATE = RUN, CP, STATE
    driver.REPORTS = TEMP / "reports" / f"{RUN}-batches"
    driver.PLANS = TEMP / "reports" / f"{RUN}-identities"
    driver.TRANSACTIONS = TEMP / "reports" / f"{RUN}-canonical"
    driver.IDENTITIES = IDENTITY_PREFIX
    driver.Canonical = Canonical


def inherited(state):
    archive_path = ROOT / state["start_sync_receipt"]
    assert digest(archive_path) == state["start_sync_receipt_sha256"]
    archive = read(archive_path)
    pause_path = ROOT / archive["pause_record"]
    assert digest(pause_path) == archive["pause_record_sha256"]
    pause = read(pause_path)
    batch = pause["pending_cohort"]
    for field in ("source_report", "identity_plan"):
        path = ROOT / batch[field]
        assert digest(path) == pause["input_receipts"][batch[field]]
    return batch, read(ROOT / batch["identity_plan"])


def resume_inherited(mode, state, *, focal_name=None, version_round=None):
    batch, plan = inherited(state)
    first, end = batch["starting_index"], batch["next_index"]
    assert first == state["initial_parent_cursor"]
    cohort = batch["cohort"]
    reused = []
    pending = []
    for expected, (group, saved) in enumerate(zip(plan["groups"], batch["groups"], strict=True)):
        source = group["provider"]
        assert saved["plan_offset"] == expected and saved["source_id"] == source
        if saved["status"] == "not_requested":
            pending.append(group)
            continue
        assert saved["status"] == "receipt_success"
        key = f"{PREVIOUS_IDENTITY_PREFIX}{cohort}-{SOURCE_CODES[source]}-{token(*group['ids'])}"
        success = False
        for row in saved["receipts"]:
            path = ROOT / row["path"]
            data = read(path)
            assert path.stem.startswith(key + "-A") and digest(path) == row["sha256"]
            assert data["owners"] == group["owners"] and data["source_id"] == source
            success |= data["status"] == "success"
            reused.append(path)
        assert success
    if mode == "hydrate":
        request = partial(driver.query, cohort=cohort)
        for group in pending:
            result = request_identities(group["ids"], group["provider"], group["owners"], request)
            print(result["query_id"], result["status"], flush=True)
        return
    driver.REPORTS = (ROOT / batch["source_report"]).parent
    driver.PLANS = (ROOT / batch["identity_plan"]).parent
    frontier = ROOT / state["source_frontier"]
    assert digest(frontier) == state["source_frontier_sha256"]
    driver.register(first, end, STATE, state["source_frontier"], read(frontier)["worklist"],
                    initial_cursor=first, inherited_identity_receipts=reused,
                    focal_name=focal_name, version_round=version_round)


def execute(mode, cursor, **review):
    state = read(STATE)
    configure()
    if cursor == state["initial_parent_cursor"]:
        if mode not in ("hydrate", "register"):
            raise ValueError("The previous run already saved the initial source report and identity plan")
        resume_inherited(mode, state, **review)
        return
    previous_report = None
    if mode == "source" and cursor == state["initial_parent_cursor"] + state["parents_per_batch"]:
        batch, _ = inherited(state)
        canonical = read(driver.TRANSACTIONS / f"{batch['cohort']}.json")
        if canonical["next_index"] != cursor:
            raise ValueError("The inherited cohort has not been registered through this cursor")
        previous_report = ROOT / batch["source_report"]
    driver.execute(mode, cursor, previous_report=previous_report, **review)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("start", "source", "plan", "hydrate", "register"))
    parser.add_argument("cursor_or_revision")
    parser.add_argument("--focal-name")
    parser.add_argument("--version-round")
    args = parser.parse_args()
    if args.mode == "start":
        state = start(args.cursor_or_revision)
        print(state["run_id"], state["next_parent"]["task_id"], state["next_backward_count"], flush=True)
    else:
        execute(args.mode, int(args.cursor_or_revision), focal_name=args.focal_name,
                version_round=args.version_round)
