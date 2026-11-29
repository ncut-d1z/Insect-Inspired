"""Retrieve CP14 frontier slices, reuse saved identities and register CP15 evidence."""
import argparse
from functools import partial
from pathlib import Path
import hashlib
import json
import subprocess
from history_run10 import blobs
from escalate_unknown_run7 import parts_for
from time import monotonic, sleep
from run10_reference_records import token
from run11_source_limits import private_directory
from run12_reference_search import deferred

from run12_canonical import CurrentCanonical, hydrate, label, plan, rows
from run12_reference_search import run
from run9_metadata_transaction import apply_batch
from search_run11_bibliography import OUT, ROOT, SCOPE, TEMP, digest, read, request

RUN = "RUN-0013"
CP = "CP-0015"
STATE = TEMP / "runs" / (RUN + ".json")
REPORTS = TEMP / "reports" / (RUN + "-batches")
PLANS = TEMP / "reports" / (RUN + "-identities")
TRANSACTIONS = TEMP / "reports" / (RUN + "-canonical")


class Canonical(CurrentCanonical):
    checkpoint = CP
    id_prefix = "R13"
    metadata_prefixes = (*CurrentCanonical.metadata_prefixes, "Q-RUN13-ID-")

    @classmethod
    def metadata_files(cls, prefix):
        if prefix != "Q-RUN13-ID-":
            return super().metadata_files(prefix)
        # Only committed current-run receipts are eligible during parallel acquisition.
        names = subprocess.check_output(["git","-C",str(ROOT),"ls-tree","-r","--name-only","HEAD","--",
                                         "temp/query-results"], encoding="utf8").splitlines()
        return [ROOT/name for name in names if Path(name).name.startswith(prefix)]


def frozen_rows(name):
    """Read a consistent CP14 dataset while a newer transaction replaces working partitions."""
    revision = read(STATE)["start_commit_sha"]
    with blobs(ROOT) as get:
        manifest = json.loads(get(revision, "temp/partitions/manifest.json"))
        for part in parts_for(name.removesuffix(".jsonl"), manifest):
            raw = get(revision, "temp/" + part["path"])
            if part.get("sha256") and hashlib.sha256(raw).hexdigest() != part["sha256"]:
                raise ValueError("Git partition hash differs from CP14")
            for line in raw.splitlines():
                if line.strip():
                    yield json.loads(line)


def query(key, source, endpoint, params, owners, why, project, *args, cohort=None, **kwargs):
    if cohort and key.startswith("ID-"):
        key = "ID-"+cohort+"-"+key[3:]
    # Retain all failure attempts and avoid charging a cached invocation again.
    used = sum(1 for prefix in ("Q-RUN13-B", "Q-RUN13-ID-") for _ in OUT.glob(prefix+"*.json"))
    if used + 4 > 1700 and not (OUT / ("Q-RUN13-" + key + "-A1.json")).exists():
        raise RuntimeError("The P3 source allocation is reserved for unfinished attempts")
    if source == "crossref" and "-DEP-" in key:
        why = "Read publisher-deposited reference lists for the ordered CP14 frontier."
    return request(key, source, endpoint, params, owners, why, project, *args,
                   run_id=RUN, checkpoint=CP, **kwargs)


def identity_marker(cohort):
    return private_directory(RUN) / ("identity-readback-" + cohort + ".json")


def confirm_identities(start, end, verified_repository):
    if not verified_repository:
        raise ValueError("Specify the independent native verification repository")
    cohort = label(start, end)
    planned = PLANS / (cohort + ".json")
    prefix = "Q-RUN13-ID-" + cohort + "-"
    files = sorted(OUT.glob(prefix + "*.json"))
    with blobs(verified_repository) as get:
        for path in [planned, *files]:
            name = path.relative_to(ROOT).as_posix()
            if hashlib.sha256(get("refs/verification/run13", name)).hexdigest() != digest(path):
                raise ValueError("Independent identity readback differs: " + name)
    present = {p.name for p in files}
    postponed = []
    for group in read(planned)["groups"]:
        provider = group["provider"]
        code = {"crossref":"CR","openalex":"OA","europepmc":"EP"}[provider]
        name = prefix + code + "-" + token(*group["ids"]) + "-A1.json"
        if name not in present:
            reason = deferred(provider, private_directory(RUN))
            if not reason:
                raise ValueError("Unattempted identity lookup without a provider deferral: " + name)
            postponed.append({"lookup":name, "reason":reason})
    marker = identity_marker(cohort)
    data = {"plan_sha256":digest(planned), "receipts":{p.name:digest(p) for p in files}, "deferred":postponed}
    temporary = marker.with_suffix(".pending")
    temporary.write_text(json.dumps(data), encoding="utf8")
    temporary.replace(marker)
    print("Verified identity inputs", cohort, len(files), "postponed", len(postponed), flush=True)


def earlier_negative_cache(start):
    previous = sorted(p for p in PLANS.glob("*.json") if read(p)["next_index"] <= start)
    cache = {}
    for planned in previous:
        marker = identity_marker(planned.stem)
        while not marker.exists():
            if (marker.parent.parent / (RUN + "-sync-halt")).exists():
                raise RuntimeError("Research paused for Git recovery")
            sleep(3)
        checked = read(marker)
        if checked["plan_sha256"] != digest(planned):
            raise ValueError("Identity plan differs from its independently verified copy")
        for name, stamped in checked["receipts"].items():
            path = OUT / name
            if digest(path) != stamped:
                raise ValueError("Prior lookup changed")
            q = read(path)
            if q["status"] == "success" and q.get("page_complete"):
                for identifier in q.get("missing_identifiers", []):
                    cache[q["source_id"],identifier] = path
    return cache


def apply(start, end, hooks=()):
    before = monotonic()
    data, inputs, paths = rows(start, end, state_path=STATE, reports=REPORTS)
    TRANSACTIONS.mkdir(exist_ok=True)
    report = TRANSACTIONS / (label(start, end) + ".json")
    prior = sorted(TRANSACTIONS.glob("*.json"))
    if report.exists() or (read(prior[-1])["next_index"] if prior else 0) != start:
        raise ValueError("Canonical queue is not at the requested start")
    owners = {row[0]["task_id"] for row in data}
    identity_receipts = [p for p in Canonical.metadata_files("Q-RUN13-ID-")
                         if any(x["task_id"] in owners for x in read(p)["owners"])]
    paths.update(identity_receipts)
    reviews = {}
    hooks = list(hooks)
    for supplementary in ("run13_version_addendum", "run13_insect_addendum"):
        if supplementary in hooks or any(supplementary in read(p).get("side_reviews", {}) for p in prior):
            continue
        module_path = "scripts/" + supplementary + ".py"
        if not subprocess.check_output(["git", "ls-tree", "--name-only", "HEAD", "--", module_path], cwd=ROOT).strip():
            continue
        from importlib import import_module
        supplement = import_module(supplementary)
        if supplementary == "run13_version_addendum" and not getattr(supplement, "ready_for_canonical", False):
            continue
        report_path = supplement.REPORT.relative_to(ROOT).as_posix()
        if subprocess.check_output(["git", "ls-tree", "--name-only", "HEAD", "--", report_path], cwd=ROOT).strip():
            hooks.append(supplementary)
    for name in hooks:
        from importlib import import_module
        module = import_module(name)
        if not module.REPORT.is_file() or any(name in read(p).get("side_reviews", {}) for p in prior):
            raise ValueError("Missing or already registered review " + name)
        reviews[name] = module
        paths.update(module.input_queries())
    for planned in PLANS.glob("*.json"):
        recorded = read(planned)
        if recorded["starting_index"] <= start and end <= recorded["next_index"]:
            inputs.add(planned)
            for row in recorded.get("same_run_complete_negative_lookups", []):
                path = OUT / (row["query_id"] + ".json")
                if digest(path) != recorded["input_receipts"][path.relative_to(ROOT).as_posix()]:
                    raise ValueError("Cached missing identifier receipt changed")
                inputs.add(path)
    ledger = Canonical(data, inputs, paths)
    coverage = ledger.register(data)
    reviewed = {name: module.register(ledger) for name, module in reviews.items()}
    ledger.account(paths)
    counts = {k: len(v) for k, v in ledger.adds.items() if v}
    record = dict(run_id=RUN, scope_id=SCOPE, checkpoint_id=CP, starting_index=start, next_index=end,
                  created_at_utc=ledger.now, source_frontier=read(STATE)["source_frontier"],
                  coverage=coverage, discovered_worklist=ledger.new_frontier, added_counts=counts,
                  input_receipts={p.relative_to(ROOT).as_posix():digest(p) for p in ledger.input_paths},
                  side_reviews=reviewed)
    assembled = monotonic()
    print("Assembled", label(start, end), "seconds", round(assembled - before, 2), flush=True)
    apply_batch(ledger.changes, {k: list(v.values()) for k,v in ledger.adds.items() if v},
                record, report.relative_to(ROOT).as_posix(), allow_parallel_files=True)
    completed = monotonic()
    print("Registered", label(start, end), counts, "write_seconds", round(completed - assembled, 2),
          "total_seconds", round(completed - before, 2), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("source","plan","hydrate","confirm","apply"))
    parser.add_argument("start", type=int)
    parser.add_argument("end", type=int)
    parser.add_argument("--verified-repository", type=Path)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--groups", type=int, default=12)
    parser.add_argument("--hook", action="append", default=[], choices=("run13_gap_review","run13_version_reviews","run13_version_addendum","run13_insect_addendum"))
    a = parser.parse_args()
    queue_count = read(STATE)["queue_count"]
    if not 0 <= a.start < a.end <= queue_count:
        parser.error("Invalid saved cohort range")
    final_partial_batch = a.end == queue_count and 0 < a.end - a.start < 128
    if a.action in ("source","apply") and (a.start % 128 or (a.end - a.start != 128 and not final_partial_batch)):
        parser.error("Use aligned 128-parent batches up to the actual end of the saved queue")
    if a.action == "source":
        run(a.start, a.end-a.start, run_id=RUN, checkpoint=CP, state_path=STATE,
            reports=REPORTS, requester=query, dataset_reader=frozen_rows)
    elif a.action == "plan":
        plan(a.start, a.end, state_path=STATE, reports=REPORTS, plans=PLANS,
             run_id=RUN, checkpoint=CP, canonical=Canonical, dataset_reader=frozen_rows,
             negative_cache=earlier_negative_cache(a.start))
    elif a.action == "confirm":
        confirm_identities(a.start, a.end, a.verified_repository)
    elif a.action == "hydrate":
        hydrate(a.start, a.end, a.offset, a.groups, plans=PLANS, run_id=RUN, requester=partial(query, cohort=label(a.start,a.end)))
    else:
        handoff = private_directory(RUN) / "staged-worker-boundary"
        if handoff.exists() and a.start >= int(handoff.read_text()):
            raise RuntimeError("This unpublished batch has been assigned to the outside-lock staging worker")
        apply(a.start, a.end, a.hook)


if __name__ == "__main__":
    main()
