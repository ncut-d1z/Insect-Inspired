"""Acquire, reconcile and register ordered cohorts from the recovered CP17 frontier."""
import argparse
from functools import partial
import subprocess

from run10_reference_records import token
from run11_source_limits import private_directory
from run12_canonical import hydrate, label, plan, rows
from run12_reference_search import deferred, run
from run13_insect_addendum import register as register_abstracts
from run14_recursive import committed
from run15_frontier import Canonical as PreviousCanonical
from run15_unidentified import alternate_search
from run9_metadata_transaction import apply_batch, install_files
from search_run11_bibliography import ROOT, SCOPE, TEMP, digest, read, request

RUN, CP = "RUN-0016", "CP-0018"
STATE = TEMP / "runs" / f"{RUN}.json"
REPORTS = TEMP / "reports" / f"{RUN}-batches"
PLANS = TEMP / "reports" / f"{RUN}-identities"
TRANSACTIONS = TEMP / "reports" / f"{RUN}-canonical"
IDENTITIES = "Q-RUN16-ID-"


class Canonical(PreviousCanonical):
    checkpoint = CP
    id_prefix = "R16"
    metadata_prefixes = (*PreviousCanonical.metadata_prefixes, IDENTITIES)

    @classmethod
    def metadata_files(cls, prefix):
        return sorted(committed(prefix)) if prefix == IDENTITIES else super().metadata_files(prefix)


def query(key, *args, cohort=None, **kwargs):
    if cohort and key.startswith("ID-"):
        key = f"ID-{cohort}-{key[3:]}"
    return request(key, *args, run_id=RUN, checkpoint=CP, **kwargs)


def keep_history(stage, deleted, head, guards, protected, relative):
    # Historical checkpoints refer to immutable partition paths.
    install_files(stage, set(), head, guards, protected, relative)


def register(start, end, state_path, frontier_path, queue):
    TRANSACTIONS.mkdir(exist_ok=True)
    prior = sorted(TRANSACTIONS.glob("*.json"))
    if start != (read(prior[-1])["next_index"] if prior else 0):
        raise ValueError("Canonical cursor differs")
    data, inputs, lookups = rows(start, end, state_path=state_path, reports=REPORTS)
    cohort = label(start, end)
    plan_path = PLANS / f"{cohort}.json"
    inputs.add(plan_path)
    cohort_files = set(committed(f"{IDENTITIES}{cohort}-"))
    names = {p.stem for p in cohort_files}
    for group in read(plan_path)["groups"]:
        provider = group["provider"]
        code = {"crossref": "CR", "europepmc": "EP", "openalex": "OA"}[provider]
        key = f"{IDENTITIES}{cohort}-{code}-{token(*group['ids'])}-A1"
        if key not in names and not deferred(provider, private_directory(RUN)):
            raise ValueError(f"Missing identity receipt {key}")
    lookups.update(cohort_files)
    focal_name = {0: "temizer", 384: "movshon"}.get(start)
    if focal_name:
        focal = TEMP / "reports" / f"{RUN}-{focal_name}-review.json"
        inputs.add(focal)
        for path, checksum in read(focal)["input_receipts"].items():
            evidence = ROOT / path
            if digest(evidence) != checksum:
                raise ValueError(f"Focal evidence changed {path}")
            lookups.add(evidence)
    for path, checksum in read(plan_path)["input_receipts"].items():
        evidence = ROOT / path
        if digest(evidence) != checksum:
            raise ValueError(f"Identity evidence changed {path}")
        inputs.add(evidence)
    for p in inputs | lookups:
        rel = p.relative_to(ROOT).as_posix()
        local = subprocess.check_output(["git", "hash-object", str(p)], cwd=ROOT)
        remote = subprocess.check_output(["git", "rev-parse", f"origin/main:{rel}"], cwd=ROOT)
        if local != remote:
            raise ValueError(f"Evidence not synchronized {rel}")
    ledger = Canonical(data, inputs, lookups)
    coverage = ledger.register(data)
    side_reviews = {}
    if focal_name:
        side_reviews[focal_name] = register_abstracts(ledger, report_path=focal,
            primary=read(focal)["primary"], run_id=RUN, id_prefix="R16")
    ledger.account(lookups)
    additions = {k: list(v.values()) for k, v in ledger.adds.items() if v}
    counts = {k: len(v) for k, v in additions.items()}
    report = dict(run_id=RUN, scope_id=SCOPE, checkpoint_id=CP, starting_index=start,
                  next_index=end, next_original_parent=queue[end] if end < len(queue) else None,
                  created_at_utc=ledger.now, source_frontier=frontier_path, coverage=coverage,
                  discovered_worklist=ledger.new_frontier, added_counts=counts, side_reviews=side_reviews,
                  input_receipts={p.relative_to(ROOT).as_posix(): digest(p) for p in ledger.input_paths})
    print("Canonical additions", counts, flush=True)
    target = (TRANSACTIONS / f"{cohort}.json").relative_to(ROOT).as_posix()
    apply_batch(ledger.changes, additions, report, target, allow_parallel_files=True,
                stage_publisher=keep_history)


def execute(mode, start):
    state_path = STATE if start < 256 else STATE.with_stem(f"{RUN}-extended")
    state = read(state_path)
    frontier = ROOT / state["source_frontier"]
    if digest(frontier) != state["source_frontier_sha256"]:
        raise ValueError("Changed source frontier")
    queue = read(frontier)["worklist"]
    end = min(start + 128, state["queue_count"])
    if start < 0 or start % 128 or end <= start or end > len(queue):
        raise ValueError("Use a saved ordered 128-parent cohort")
    if mode == "source":
        run(start, end - start, run_id=RUN, checkpoint=CP, state_path=state_path, reports=REPORTS,
            requester=query)
        alternate_search(queue[start:end], REPORTS / f"{label(start, end)}.json", query, RUN)
    elif mode == "plan":
        negatives = {}
        for prefix in Canonical.metadata_prefixes:
            for path in Canonical.metadata_files(prefix):
                receipt = read(path)
                if receipt["status"] == "success" and receipt.get("page_complete"):
                    for identifier in receipt.get("missing_identifiers", []):
                        negatives[receipt["source_id"], identifier] = path
        plan(start, end, state_path=state_path, reports=REPORTS, plans=PLANS, run_id=RUN, checkpoint=CP,
             canonical=Canonical, negative_cache=negatives)
    elif mode == "hydrate":
        cohort = label(start, end)
        groups = len(read(PLANS / f"{cohort}.json")["groups"])
        hydrate(start, end, 0, groups, plans=PLANS, run_id=RUN,
                requester=partial(query, cohort=cohort))
    else:
        register(start, end, state_path, state["source_frontier"], queue)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("source", "plan", "hydrate", "register"))
    parser.add_argument("start", type=int)
    args = parser.parse_args()
    execute(args.mode, args.start)
