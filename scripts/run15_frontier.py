"""Resume an ordered 128-parent bibliography slice of the verified CP16 frontier."""
import argparse
from functools import partial
from pathlib import Path

from run11_source_limits import private_directory
from run12_canonical import hydrate, label, plan, rows
from run12_reference_search import run
from run14_recursive import Canonical as PreviousCanonical, committed
from search_run11_bibliography import OUT, ROOT, TEMP, digest, read, request
from storage import iter_logical

RUN, CP = "RUN-0015", "CP-0017"
STATE = TEMP / "runs" / (RUN + ".json")
REPORTS = TEMP / "reports" / (RUN + "-batches")
PLANS = TEMP / "reports" / (RUN + "-identities")


class Canonical(PreviousCanonical):
    checkpoint = CP
    id_prefix = "R15"
    metadata_prefixes = (*PreviousCanonical.metadata_prefixes, "Q-RUN15-ID-")

    @classmethod
    def metadata_files(cls, prefix):
        if prefix == "Q-RUN15-ID-":
            return sorted(committed(prefix))
        return super().metadata_files(prefix)


def query(key, source, endpoint, parameters, owners, reason, project, *args, cohort=None, **kwargs):
    if cohort and key.startswith("ID-"):
        key = "ID-" + cohort + "-" + key[3:]
    if source == "crossref" and "-DEP-" in key:
        reason = "Read deposited reference lists for the ordered CP16 continuation."
    return request(key, source, endpoint, parameters, owners, reason, project, *args,
                   run_id=RUN, checkpoint=CP, **kwargs)


def execute(mode, start, offset=0, groups=100):
    state = read(STATE)
    frontier_path = ROOT / state["source_frontier"]
    if digest(frontier_path) != state["source_frontier_sha256"]:
        raise ValueError("Source frontier SHA-256 changed")
    frontier = read(frontier_path)
    end = min(start + state["parents_per_batch"], state["queue_count"])
    if start < 0 or start % 128 or end <= start:
        raise ValueError("Use an ordered 128-parent archive slice")
    if set(frontier["admission_reviews"]) & {o["work_id"] for o in frontier["worklist"][start:end]}:
        raise ValueError("An inherited admission exception requires independent evidence")
    if mode == "source":
        run(start, end-start, run_id=RUN, checkpoint=CP, state_path=STATE, reports=REPORTS, requester=query)
        from run15_unidentified import alternate_search
        alternate_search(frontier["worklist"][start:end], REPORTS/(label(start,end)+".json"),query,RUN)
    elif mode == "plan":
        negatives = {}
        for path in Canonical.metadata_files("Q-RUN15-ID-"):
            q = read(path)
            if q["status"] == "success" and q.get("page_complete"):
                for identifier in q.get("missing_identifiers", []):
                    negatives[q["source_id"], identifier] = path
        plan(start, end, state_path=STATE, reports=REPORTS, plans=PLANS, run_id=RUN,
             checkpoint=CP, canonical=Canonical, negative_cache=negatives)
    else:
        hydrate(start, end, offset, groups, plans=PLANS, run_id=RUN,
                requester=partial(query, cohort=label(start, end)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("source", "plan", "hydrate"))
    parser.add_argument("start", type=int)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--groups", type=int, default=100)
    args = parser.parse_args()
    execute(args.mode, args.start, args.offset, args.groups)
