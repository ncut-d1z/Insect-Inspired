"""Apply a verified RUN-0015 source batch to the existing partitioned research ledgers."""
import argparse
from collections import defaultdict
from pathlib import Path
import subprocess

from integrate_run10_references import source
from run10_reference_records import token
from run11_source_limits import private_directory
from run12_canonical import label, rows
from run12_reference_search import deferred
from run13_insect_addendum import register as register_abstracts
from run15_frontier import CP, RUN, PLANS, REPORTS, STATE, Canonical
from run9_metadata_transaction import apply_batch, install_files
from search_run11_bibliography import OUT, ROOT, SCOPE, TEMP, digest, read
from storage import iter_logical, matching_logical

TRANSACTIONS = TEMP / "reports" / (RUN + "-canonical")
FOCAL = TEMP / "reports" / (RUN + "-focal-reviews.json")
ISSUES = TEMP / "reports" / (RUN + "-cited-journal-issues.json")


def journal_issues(ledger):
    report = read(ISSUES)
    items = [r for r in report["items"] if r["manual_reviewed"] and r["version_supported"]]
    targets = {r["cited_work_id"] for r in items}
    versions = defaultdict(list)
    for version in iter_logical("versions.jsonl"):
        if version["work_id"] in targets:
            versions[version["work_id"]].append(version)
    for task in matching_logical("tasks.jsonl", {"task_id": {r["task_id"] for r in items}}):
        ledger.latest[task["task_id"]] = task
    for item in items:
        tid, wid = item["task_id"], item["cited_work_id"]
        old = ledger.latest[tid]
        if old["event_sequence"] != item["prior_event"] or old["task_state"] != "needs_disambiguation":
            raise ValueError("Original cited-version task changed " + tid)
        evidence = read(OUT / (item["med_query"] + ".json"))
        label_text = f"{item['journal']} {item['year']}, {item['volume']}({item['issue']}), {item['pages']}"
        src = source(evidence, "MED:" + item["pmid"], "MED journal issue and pagination", label_text)
        matches = [v for v in versions[wid] if v["version_type"] == "version_of_record"
                   and (v.get("version_date") or "")[:4] == item["year"]
                   and v.get("identifiers", {}).get("pmid") == item["pmid"]]
        if len(matches) > 1:
            raise ValueError("Ambiguous publication record " + wid)
        if matches:
            vid = matches[0]["version_id"]
        else:
            vid = "V-R15-" + token(wid, "journal-issue", item["pmid"], item["year"], item["volume"], item["pages"])
            version = dict(version_id=vid, work_id=wid, version_type="version_of_record", version_date=item["year"],
                           identifiers={"pmid": item["pmid"], "doi": item["cited_doi"]}, source=src, url=src["url"],
                           file_records=[], verification_status="source_supported",
                           related_version_ids=[v["version_id"] for v in versions[wid]],
                           version_materialization="bibliographic_only", field_states={}, notes=label_text)
            versions[wid].append(ledger.add("versions", version))
        rid = "MR-R15-ISSUE-" + token(tid)
        note = f"施引书目第 {item['position']} 项与 MED:{item['pmid']} 的题名、署名、年份、刊名、卷和首页相符。所引期刊发表记录为 {label_text}。"
        ledger.add("manual-reviews", dict(review_id=rid, run_id=RUN, review_type="original_cited_version_bibliography",
                   entity_id=item["citing_work_id"], reviewer="Codex 书目复核", recorded_at_utc=report["reviewed_at_utc"],
                   artifact=ISSUES.relative_to(ROOT).as_posix(), notes=note))
        event = ledger.task(tid, item["citing_work_id"], old["task_type"], note,
                            "verified_complete", item["evidence_queries"], source_id=old["source_id"])
        event["cursor"] = None
        event["normalized_parameters"].update(cited_manifestation=vid, reviewed_target_work_id=wid,
            deposit_position=item["position"], review_disposition="cited_journal_publication_supported")
        event["supporting_record_ids"] = list(dict.fromkeys([*old["supporting_record_ids"], *event["supporting_record_ids"],
                                                            item["occurrence_id"], rid, vid]))
        if any(event.get(k) != old.get(k) for k in ("unknown_since_utc","deadline_at_utc")):
            raise ValueError("Historical clock changed " + tid)
    return report["counts"]


def register(start):
    state = read(STATE)
    end = min(start + 128, state["queue_count"])
    cohort = label(start, end)
    prior = sorted(TRANSACTIONS.glob("*.json"))
    if start != (read(prior[-1])["next_index"] if prior else 0) or end <= start:
        raise ValueError("Canonical cursor differs")
    data, inputs, lookups = rows(start, end, state_path=STATE, reports=REPORTS)
    planpath = PLANS / (cohort + ".json")
    plan = read(planpath)
    inputs.add(planpath)
    identity = Canonical.metadata_files("Q-RUN15-ID-")
    cohort_files = {p for p in identity if p.name.startswith("Q-RUN15-ID-" + cohort + "-")}
    names = {p.stem for p in cohort_files}
    for group in plan["groups"]:
        provider = group["provider"]
        code = {"crossref":"CR","europepmc":"EP","openalex":"OA"}[provider]
        name = "-".join(("Q-RUN15-ID", cohort, code, token(*group["ids"]), "A1"))
        if name not in names and not deferred(provider, private_directory(RUN)):
            raise ValueError("Missing committed identifier receipt " + name)
    lookups.update(cohort_files)
    for path, checksum in plan["input_receipts"].items():
        if digest(ROOT / path) != checksum:
            raise ValueError("Identity evidence changed " + path)
        inputs.add(ROOT / path)
    if start == 0:
        for reportpath in (FOCAL, ISSUES):
            inputs.add(reportpath)
            for name, checksum in read(reportpath)["input_receipts"].items():
                path = ROOT / name
                if digest(path) != checksum:
                    raise ValueError("Side evidence changed " + name)
                inputs.add(path)
                if path.parent == OUT and path.name.startswith("Q-RUN15-"):
                    lookups.add(path)
    for p in inputs | lookups:
        rel = p.relative_to(ROOT).as_posix()
        local_oid = subprocess.check_output(["git","-C",str(ROOT),"hash-object",str(p)]).strip()
        remote_oid = subprocess.check_output(["git","-C",str(ROOT),"rev-parse","origin/main:"+rel]).strip()
        if local_oid != remote_oid:
            raise ValueError("Evidence not yet synchronized " + rel)
    ledger = Canonical(data, inputs, lookups)
    coverage = ledger.register(data)
    side = {}
    if start == 0:
        side["entities_and_abstracts"] = register_abstracts(ledger, report_path=FOCAL, primary="Q-RUN15-FOCAL-INSECT-A1",
                                                           run_id=RUN, id_prefix="R15")
        side["journal_issues"] = journal_issues(ledger)
    ledger.account(lookups)
    added = {k:list(v.values()) for k,v in ledger.adds.items() if v}
    counts = {k:len(v) for k,v in added.items()}
    frontier = read(ROOT / state["source_frontier"])["worklist"]
    result = dict(run_id=RUN, scope_id=SCOPE, checkpoint_id=CP, starting_index=start, next_index=end,
                  next_original_parent=frontier[end] if end < len(frontier) else None,
                  created_at_utc=ledger.now, source_frontier=state["source_frontier"], coverage=coverage,
                  discovered_worklist=ledger.new_frontier, added_counts=counts, side_reviews=side,
                  input_receipts={p.relative_to(ROOT).as_posix():digest(p) for p in ledger.input_paths})
    print("Canonical registrations",counts,flush=True)
    TRANSACTIONS.mkdir(exist_ok=True)
    outfile=(TRANSACTIONS/(cohort+".json")).relative_to(ROOT).as_posix()
    def install(stage,deleted,head,guards,protected,relative):
        current=subprocess.check_output(["git","-C",str(ROOT),"rev-parse","HEAD"],text=True).strip()
        if current != head:
            for at in range(0,len(protected),60):
                subprocess.run(["git","-C",str(ROOT),"diff","--quiet",head,current,"--",*protected[at:at+60]],check=True)
        install_files(stage,deleted,current,guards,protected,relative)
    apply_batch(ledger.changes,added,result,outfile,allow_parallel_files=True,stage_publisher=install)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("start",type=int)
    register(parser.parse_args().start)
