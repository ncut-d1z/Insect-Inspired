"""Retrieve CP14 frontier slices, reuse saved identities and register CP15 evidence."""
import argparse
from functools import partial
from pathlib import Path
import hashlib
import json
import re
import subprocess
from history_run10 import blobs
from escalate_unknown_run7 import parts_for
from time import monotonic, sleep
from run10_reference_records import doi, norm, token
from run11_source_limits import locked, private_directory
from run12_reference_search import deferred

from run12_canonical import CurrentCanonical, hydrate, label, plan, rows
from run12_reference_search import run
from run9_metadata_transaction import apply_batch, install_files, stamp_file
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

    def printed_chapter_title(self, raw):
        if raw.get("article-title") or raw.get("chapter-title") or not raw.get("volume-title"):
            return None
        identifier = doi(raw.get("DOI"))
        first_page = str(raw.get("first-page") or "").strip()
        byline = raw.get("author") or ""
        printed = re.split(r"\bIn\s*:\s*",raw.get("unstructured") or "",maxsplit=1,flags=re.I)
        if not identifier or not first_page or not byline or not raw.get("year") or len(printed)!=2:
            return None
        chapter,container = printed
        volume_title = norm(raw["volume-title"])
        if not volume_title or volume_title not in norm(container):
            return None
        if not re.search(r"\b(?:pp?\.?|pages?)\s*" + re.escape(first_page) + r"(?!\w)",container,re.I):
            return None
        records = [r for r,q in self.metas.get(identifier,()) if q["source_id"]=="crossref" and r.get("doi")==identifier]
        matches = set()
        for record in records:
            authors = record.get("authors") or []
            family = (authors[0].get("lastName") or "") if authors else ""
            registered_page = re.split(r"[-–—]",str(record.get("pages") or ""),maxsplit=1)[0].strip()
            title = record.get("title") or ""
            author_pattern = r"(?<!\w)" + re.escape(family) + r"(?!\w)"
            if (record.get("document_type")!="book-chapter" or not family or not norm(title)
                    or str(record.get("year") or "")!=str(raw.get("year") or "")
                    or registered_page!=first_page or not norm(chapter).endswith(norm(title))
                    or not re.search(author_pattern,byline,re.I) or not re.search(author_pattern,chapter,re.I)):
                return None
            matches.add(title)
        return next(iter(matches)) if len(matches)==1 else None

    def resolve(self, raw, query_record, owner, relation):
        if query_record["source_id"]=="crossref":
            title = self.printed_chapter_title(raw)
            if title:
                # This projection is for matching only. The stored occurrence retains
                # the original volume-title, printed reference and registry DOI attribution.
                raw = {**raw,"chapter-title":title}
        return super().resolve(raw,query_record,owner,relation)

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


def active_synchronization():
    if (private_directory(RUN).parent / (RUN + "-sync-halt")).exists():
        raise RuntimeError("Earlier native Git synchronization requires recovery")


def install_stage(stage, start, end, *, run_id=RUN, state_path=STATE, transactions=TRANSACTIONS):
    stage = stage.resolve(strict=True)
    if stage.is_symlink() or stage.parent != ROOT.parent.resolve() or not stage.name.startswith("insect-deadlines-"):
        raise ValueError("Unexpected canonical staging directory")
    data = read(stage / f"run{int(run_id[4:])}-install.json")
    report_name = (transactions / (label(start,end) + ".json")).relative_to(ROOT).as_posix()
    if data["report"] != report_name:
        raise ValueError("Staging coordinates differ")
    head = subprocess.check_output(["git","rev-parse","HEAD"], cwd=ROOT, text=True).strip()
    subprocess.run(["git","merge-base","--is-ancestor",data["baseline"],head], cwd=ROOT, check=True)
    # Source/code commits may advance main while this worker builds its private files.
    # Every canonical partition and top-level input must still match the generation it read.
    generation = ["temp/partitions",":(top,glob)temp/*.jsonl", "temp/schema.json","temp/snapshots/scope.json",
                  state_path.relative_to(ROOT).as_posix(),transactions.relative_to(ROOT).as_posix()]
    subprocess.run(["git","diff","--quiet",data["baseline"],head,"--",*generation], cwd=ROOT, check=True)
    for name, expected in data["outputs"].items():
        path = stage / "files" / name
        if path.is_symlink() or not path.resolve().is_relative_to((stage / "files").resolve()) or digest(path) != expected:
            raise ValueError("Prepared output changed: " + name)
    record = read(stage / "files" / report_name)
    record["before_commit"] = head
    stamp_file(stage, report_name, record)
    install_files(stage, set(data["deleted"]), head, data["guards"], data["protected"], list(data["outputs"]))


def publish_stage(start, end, baseline, verified_repository, powershell, stage, deleted, _head, guards, protected, relative,
                  *, run_id=RUN, transactions=TRANSACTIONS):
    if (private_directory(run_id).parent / (run_id + "-sync-halt")).exists():
        raise RuntimeError("Earlier native Git synchronization requires recovery")
    report_name = (transactions / (label(start,end) + ".json")).relative_to(ROOT).as_posix()
    inputs = dict(report=report_name,baseline=baseline,deleted=sorted(deleted),guards=guards,protected=protected,
                  outputs={name:digest(stage/"files"/name) for name in relative})
    (stage / f"run{int(run_id[4:])}-install.json").write_text(json.dumps(inputs), encoding="utf8")
    subprocess.run([str(powershell),"-NoProfile","-NonInteractive","-File",str(ROOT / "scripts/Publish-Run13CanonicalStage.ps1"),
                    "-Stage",str(stage),"-Start",str(start),"-End",str(end),"-VerificationRepository",str(verified_repository),"-RunId",run_id],
                   cwd=ROOT, check=True)


def apply(start, end, hooks=(), *, verified_repository=None, powershell=None):
    before = monotonic()
    baseline = subprocess.check_output(["git","rev-parse","HEAD"], cwd=ROOT, text=True).strip()
    stage_publisher = None
    if verified_repository is not None:
        if not powershell:
            raise ValueError("The Windows PowerShell executable is required for staged publication")
        stage_publisher = partial(publish_stage,start,end,baseline,verified_repository,powershell)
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
    for supplementary in ("run13_version_addendum", "run13_version_endpoints", "run13_insect_addendum", "run13_affiliation_addendum"):
        if supplementary in hooks or any(supplementary in read(p).get("side_reviews", {}) for p in prior):
            continue
        if supplementary == "run13_version_endpoints":
            earlier = [read(p) for p in prior]
            if not any("run13_version_addendum" in item.get("side_reviews", {}) for item in earlier):
                continue
            graph = "temp/reports/RUN-0013-version-endpoint-disposition.json"
            if any(graph in item.get("input_receipts", {}) for item in earlier):
                continue
        if supplementary == "run13_affiliation_addendum":
            if "run13_insect_addendum" not in hooks and not any("run13_insect_addendum" in read(p).get("side_reviews", {}) for p in prior):
                continue
        module_path = "scripts/" + supplementary + ".py"
        if not subprocess.check_output(["git", "ls-tree", "--name-only", "HEAD", "--", module_path], cwd=ROOT).strip():
            continue
        from importlib import import_module
        supplement = import_module(supplementary)
        if supplementary in ("run13_version_addendum","run13_version_endpoints","run13_affiliation_addendum") and not getattr(supplement, "ready_for_canonical", False):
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
    active_synchronization()
    assembled = monotonic()
    print("Assembled", label(start, end), "seconds", round(assembled - before, 2), flush=True)
    apply_batch(ledger.changes, {k: list(v.values()) for k,v in ledger.adds.items() if v},
                record, report.relative_to(ROOT).as_posix(), allow_parallel_files=True, stage_publisher=stage_publisher)
    completed = monotonic()
    print("Registered", label(start, end), counts, "write_seconds", round(completed - assembled, 2),
          "total_seconds", round(completed - before, 2), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("source","plan","hydrate","confirm","apply","prepare","install"))
    parser.add_argument("start", type=int)
    parser.add_argument("end", type=int)
    parser.add_argument("--verified-repository", type=Path)
    parser.add_argument("--powershell", type=Path)
    parser.add_argument("--stage", type=Path)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--groups", type=int, default=12)
    parser.add_argument("--hook", action="append", default=[], choices=("run13_gap_review","run13_version_reviews","run13_version_addendum","run13_version_endpoints","run13_insect_addendum","run13_affiliation_addendum","run13_chapter_review"))
    a = parser.parse_args()
    queue_count = read(STATE)["queue_count"]
    if not 0 <= a.start < a.end <= queue_count:
        parser.error("Invalid saved cohort range")
    final_partial_batch = a.end == queue_count and 0 < a.end - a.start < 128
    if a.action in ("source","apply","prepare","install") and (a.start % 128 or (a.end - a.start != 128 and not final_partial_batch)):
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
    elif a.action == "prepare":
        if not a.verified_repository or not a.powershell:
            parser.error("Specify native PowerShell and the independent readback repository")
        control = private_directory(RUN)
        cohort = label(a.start,a.end)
        with locked(control / ("canonical-" + cohort + ".lock")):
            active_synchronization()
            report = TRANSACTIONS / (cohort + ".json")
            if report.exists():
                with blobs(a.verified_repository) as get:
                    raw = get("refs/verification/run13",report.relative_to(ROOT).as_posix())
                if hashlib.sha256(raw).hexdigest() != digest(report):
                    raise ValueError("Existing cohort differs from its independent readback")
                print("Cohort already independently verified",cohort,flush=True)
            else:
                apply(a.start,a.end,a.hook,verified_repository=a.verified_repository,powershell=a.powershell)
    elif a.action == "install":
        if not a.stage:
            parser.error("Specify the private prepared stage")
        install_stage(a.stage,a.start,a.end)
    else:
        handoff = private_directory(RUN) / "staged-worker-boundary"
        if handoff.exists() and a.start >= int(handoff.read_text()):
            raise RuntimeError("This unpublished batch has been assigned to the outside-lock staging worker")
        apply(a.start, a.end, a.hook)


if __name__ == "__main__":
    main()
