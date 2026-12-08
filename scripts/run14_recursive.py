"""Resume ordered P3 acquisition from the independently recovered CP15 frontier."""
import argparse
from functools import partial
import hashlib
import json
import re
import subprocess
from pathlib import Path

from escalate_unknown_run7 import parts_for
from history_run10 import blobs
from run10_reference_records import doi, token
from run11_source_limits import private_directory
from run12_canonical import hydrate, label, plan, rows
from run12_reference_search import deferred, run
from run13_p3 import Canonical as PreviousCanonical, install_stage, publish_stage
from run9_metadata_transaction import apply_batch
from search_run11_bibliography import OUT, ROOT, SCOPE, TEMP, digest, read, request

RUN = "RUN-0014"
CP = "CP-0016"
STATE = TEMP / "runs" / (RUN + ".json")
REPORTS = TEMP / "reports" / (RUN + "-batches")
PLANS = TEMP / "reports" / (RUN + "-identities")
TRANSACTIONS = TEMP / "reports" / (RUN + "-canonical")


def frozen_rows(name):
    revision = read(STATE)["start_commit_sha"]
    with blobs(ROOT) as get:
        manifest = json.loads(get(revision, "temp/partitions/manifest.json"))
        for part in parts_for(name.removesuffix(".jsonl"), manifest):
            raw = get(revision, "temp/" + part["path"])
            if part.get("sha256") and hashlib.sha256(raw).hexdigest() != part["sha256"]:
                raise ValueError("CP15 partition differs from its sealed hash")
            for line in raw.splitlines():
                if line.strip():
                    yield json.loads(line)


def committed(pattern):
    names = subprocess.check_output(["git", "-C", str(ROOT), "ls-tree", "-r", "--name-only", "HEAD",
                                     "--", "temp/query-results"], encoding="utf8").splitlines()
    return [ROOT / name for name in names if Path(name).name.startswith(pattern)]


class Canonical(PreviousCanonical):
    checkpoint = CP
    id_prefix = "R14"
    metadata_prefixes = (*PreviousCanonical.metadata_prefixes, "Q-RUN14-ID-")

    @classmethod
    def metadata_files(cls, prefix):
        return committed(prefix) if prefix == "Q-RUN14-ID-" else super().metadata_files(prefix)

    def resolve(self, raw, query_record, owner, relation):
        if query_record["source_id"] == "crossref":
            identifier = doi(raw.get("DOI"))
            records = [r for r, q in self.metas.get(identifier, ()) if q["source_id"] == "crossref"]
            chapter = (raw.get("chapter-title") or
                       re.search(r"\bIn\s*:\s*\S", raw.get("unstructured") or "", re.I))
            if chapter and any(r.get("document_type") in {"book", "monograph", "edited-book", "reference-book"}
                               for r in records):
                return None, [identifier], "identifier_title_conflict"
        return super().resolve(raw, query_record, owner, relation)


def query(key, provider, endpoint, params, owners, reason, project, *args, cohort=None, **kwargs):
    if cohort and key.startswith("ID-"):
        key = "ID-" + cohort + "-" + key[3:]
    if provider == "crossref" and "-DEP-" in key:
        reason = "Read deposited reference lists for the ordered CP15 frontier."
    return request(key, provider, endpoint, params, owners, reason, project, *args,
                   run_id=RUN, checkpoint=CP, **kwargs)


def saved_negative_lookups():
    cache = {}
    for path in committed("Q-RUN14-ID-"):
        q = read(path)
        if q["status"] == "success" and q.get("page_complete"):
            for identifier in q.get("missing_identifiers", []):
                cache[q["source_id"], identifier] = path
    return cache


def integrate(start, end, repository, powershell):
    baseline = subprocess.check_output(["git","rev-parse","HEAD"], cwd=ROOT, text=True).strip()
    data, inputs, sources = rows(start, end, state_path=STATE, reports=REPORTS)
    plan_path = PLANS / (label(start, end) + ".json")
    planned = read(plan_path)
    inputs.add(plan_path)
    sources.update(committed("Q-RUN14-ID-" + label(start, end) + "-"))
    names = {p.stem for p in sources}
    source_codes = {"crossref":"CR", "openalex":"OA", "europepmc":"EP"}
    for group in planned["groups"]:
        provider = group["provider"]
        first = "-".join(("Q-RUN14-ID", label(start,end), source_codes[provider], token(*group["ids"]), "A1"))
        if first not in names and not deferred(provider, private_directory(RUN)):
            raise ValueError("Missing identity query " + first)
    with blobs(repository) as get:
        for p in inputs | sources:
            if hashlib.sha256(get("refs/verification/run14", p.relative_to(ROOT).as_posix())).hexdigest() != digest(p):
                raise ValueError("GitHub readback differs: " + p.name)
    for name, expected in planned.get("input_receipts", {}).items():
        path = ROOT / name
        if digest(path) != expected:
            raise ValueError("Cached identity provenance changed: " + name)
        inputs.add(path)
    TRANSACTIONS.mkdir(exist_ok=True)
    report = TRANSACTIONS / (label(start, end) + ".json")
    prior = sorted(TRANSACTIONS.glob("*.json"))
    if report.exists() or (read(prior[-1])["next_index"] if prior else 0) != start:
        raise ValueError("Canonical cursor does not match the submitted slice")
    supplements = []
    routes = []
    side = {}
    supplement_report = "temp/reports/RUN-0014-gap-reviewed.json"
    seen = {k for p in prior for k in read(p).get("side_reviews",{})}
    def verified(name):
        return subprocess.check_output(["git","-C",str(repository),"ls-tree","--name-only","refs/verification/run14","--",name]).strip()
    import run14_supplement
    import run14_journal_issues
    attach = "gaps" not in seen and verified(supplement_report)
    attach_routes = "other_doi_routes" not in seen and verified(run14_supplement.ROUTES.relative_to(ROOT).as_posix())
    attach_issues = "journal_issues" not in seen and verified(run14_journal_issues.REPORT.relative_to(ROOT).as_posix())
    def bind_supplement(linked,lookups):
        inputs.update(linked)
        sources.update(lookups)
        with blobs(repository) as get:
            for p in linked | lookups:
                if hashlib.sha256(get("refs/verification/run14",p.relative_to(ROOT).as_posix())).hexdigest()!=digest(p):
                    raise ValueError("Supplement has not completed independent readback: "+p.name)
    if attach:
        supplements, linked, lookups = run14_supplement.inputs()
        bind_supplement(linked,lookups)
    if attach_routes:
        routes, linked, lookups = run14_supplement.route_inputs()
        bind_supplement(linked,lookups)
    if attach_issues:
        issue_report = read(run14_journal_issues.REPORT)
        linked = {run14_journal_issues.REPORT}
        for name, expected in issue_report["input_receipts"].items():
            path = ROOT / name
            if digest(path) != expected:
                raise ValueError("Journal issue evidence changed: " + name)
            linked.add(path)
        bind_supplement(linked, set())
    ledger = Canonical(data + supplements + routes, inputs, sources)
    coverage = ledger.register(data)
    if attach:
        extra = ledger.register(supplements)
        side = run14_supplement.register(ledger,extra)
    if attach_routes:
        side["other_doi_routes"]=run14_supplement.register_routes(ledger,ledger.register(routes))
    if attach_issues:
        side["journal_issues"] = run14_journal_issues.register(ledger)
    ledger.account(sources)
    additions = {k: list(v.values()) for k, v in ledger.adds.items() if v}
    record = dict(run_id=RUN, scope_id=SCOPE, checkpoint_id=CP, starting_index=start, next_index=end,
                  created_at_utc=ledger.now, source_frontier=read(STATE)["source_frontier"],
                  coverage=coverage, discovered_worklist=ledger.new_frontier,
                  added_counts={k: len(v) for k, v in additions.items()},
                  input_receipts={p.relative_to(ROOT).as_posix(): digest(p) for p in ledger.input_paths},
                  side_reviews=side)
    publish = partial(publish_stage, start, end, baseline, repository, powershell, run_id=RUN, transactions=TRANSACTIONS)
    apply_batch(ledger.changes, additions, record, report.relative_to(ROOT).as_posix(),
                allow_parallel_files=True, stage_publisher=publish)
    print(label(start, end), record["added_counts"], flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("source", "plan", "hydrate", "integrate", "install"))
    parser.add_argument("start", type=int)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--groups", type=int, default=12)
    parser.add_argument("--stage", type=Path)
    parser.add_argument("--verified-repository", type=Path)
    parser.add_argument("--powershell", type=Path)
    args = parser.parse_args()
    state = read(STATE)
    start = args.start
    end = min(start + 128, state["queue_count"])
    if start < 0 or start % 128 or end <= start:
        raise ValueError("Expected a saved 128-parent queue boundary")
    frontier = read(ROOT / state["source_frontier"])
    if set(frontier.get("admission_reviews", {})) & {o["work_id"] for o in frontier["worklist"][start:end]}:
        raise ValueError("A parent in this slice requires independent admission evidence")
    if args.action == "source":
        run(start, end-start, run_id=RUN, checkpoint=CP, state_path=STATE, reports=REPORTS,
            requester=query, dataset_reader=frozen_rows)
    elif args.action == "plan":
        plan(start, end, state_path=STATE, reports=REPORTS, plans=PLANS, run_id=RUN, checkpoint=CP,
             canonical=Canonical, dataset_reader=frozen_rows, negative_cache=saved_negative_lookups())
    elif args.action == "hydrate":
        hydrate(start, end, args.offset, args.groups, plans=PLANS, run_id=RUN,
                requester=partial(query, cohort=label(start, end)))
    elif args.action == "install" and args.stage:
        install_stage(args.stage, start, end, run_id=RUN, state_path=STATE, transactions=TRANSACTIONS)
    elif args.action == "integrate" and args.verified_repository and args.powershell:
        integrate(start, end, args.verified_repository, args.powershell)
    else:
        parser.error("Specify the staging directory for install or native Git repository and PowerShell for integrate")


if __name__ == "__main__":
    main()
