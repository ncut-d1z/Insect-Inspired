"""Continue the ordered RUN-0018 queue after its wall-clock budget expired."""
import argparse

import run16_frontier as driver
from run18_frontier import Canonical as PreviousCanonical
from search_run11_bibliography import ROOT, TEMP, digest, read, request

RUN, CP = "RUN-0019", "CP-0021"
STATE = TEMP / "runs" / f"{RUN}.json"
IDENTITIES = "Q-RUN19-ID-"


def query(key, *args, **kwargs):
    return request(key, *args, run_id=RUN, checkpoint=CP, **kwargs)


class Canonical(PreviousCanonical):
    checkpoint = CP
    id_prefix = "R19"
    metadata_prefixes = (*PreviousCanonical.metadata_prefixes, IDENTITIES)

    @classmethod
    def metadata_files(cls, prefix):
        if prefix == "Q-RUN18-ID-":
            return sorted(driver.committed(prefix))
        return super().metadata_files(prefix)


def execute(mode, cursor, **review):
    from run19_resume import inherited_queue

    state = read(STATE)
    if state["status"] != "active" or state["canonical_parent_cursor"] != cursor:
        raise ValueError("Use the current cursor of the active RUN-0019")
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
        previous_report = TEMP / "reports/RUN-0018-batches" / f"{driver.label(initial-128, initial)}.json"
    driver.execute(mode, cursor, previous_report=previous_report, **review)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("source", "plan", "hydrate", "register"))
    parser.add_argument("cursor", type=int)
    parser.add_argument("--focal-name")
    parser.add_argument("--version-round")
    args = parser.parse_args()
    execute(args.mode, args.cursor, focal_name=args.focal_name, version_round=args.version_round)
