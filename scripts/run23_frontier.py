"""Continue the ordered RUN-0022 queue after its wall-clock budget expired."""
import argparse
from datetime import datetime, timedelta, timezone

import run16_frontier as driver
from run22_frontier import Canonical as PreviousCanonical
from search_run11_bibliography import ROOT, TEMP, digest, read, request

RUN, CP = "RUN-0023", "CP-0025"
STATE = TEMP / "runs" / f"{RUN}.json"
IDENTITIES = "Q-RUN23-ID-"


def query(key, *args, **kwargs):
    return request(key, *args, run_id=RUN, checkpoint=CP, **kwargs)


class Canonical(PreviousCanonical):
    checkpoint = CP
    id_prefix = "R23"
    metadata_prefixes = (*PreviousCanonical.metadata_prefixes, IDENTITIES)

    @classmethod
    def metadata_files(cls, prefix):
        if prefix == "Q-RUN22-ID-":
            return sorted(driver.committed(prefix))
        return super().metadata_files(prefix)


def execute(mode, cursor, **review):
    from run23_resume import inherited_queue

    state = read(STATE)
    if state["status"] != "active" or state["canonical_parent_cursor"] != cursor:
        raise ValueError("Use the current cursor of the active RUN-0023")
    deadline = datetime.fromisoformat(state["started_at_utc"]) + timedelta(hours=state["budget"]["wall_clock_hours"])
    if datetime.now(timezone.utc) >= deadline:
        raise ValueError("RUN-0023 reached its wall-clock budget")
    frontier = ROOT / state["source_frontier"]
    if digest(frontier) != state["source_frontier_sha256"]:
        raise ValueError("Saved source frontier changed")
    _, pending = inherited_queue(state)
    initial = state["initial_parent_cursor"]
    end = min(cursor + state["parents_per_batch"], state["queue_count"])
    if cursor < initial or end <= cursor or pending[cursor-initial:end-initial] != read(frontier)["worklist"][cursor:end]:
        raise ValueError("Original source cohort differs from the restored continuation")
    driver.RUN, driver.CP, driver.STATE = RUN, CP, STATE
    driver.REPORTS = TEMP / "reports" / f"{RUN}-batches"
    driver.PLANS = TEMP / "reports" / f"{RUN}-identities"
    driver.TRANSACTIONS = TEMP / "reports" / f"{RUN}-canonical"
    driver.IDENTITIES, driver.Canonical = IDENTITIES, Canonical
    previous_report = None
    if mode == "source" and cursor == initial:
        previous_report = TEMP / "reports/RUN-0022-batches" / f"{driver.label(initial-128, initial)}.json"
    driver.execute(mode, cursor, previous_report=previous_report, **review)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("source", "plan", "hydrate", "register"))
    parser.add_argument("cursor", type=int)
    parser.add_argument("--focal-name")
    parser.add_argument("--version-round")
    args = parser.parse_args()
    execute(args.mode, args.cursor, focal_name=args.focal_name, version_round=args.version_round)
