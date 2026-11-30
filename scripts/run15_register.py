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


def journal_issues(ledger, report_path=ISSUES, *, run_id=RUN, id_prefix="R15"):
    report = read(report_path)
    items = [r for r in report["items"] if r["manual_reviewed"] and r["version_supported"]]
    targets = {r["cited_work_id"] for r in items}
    versions = defaultdict(list)
    for version in iter_logical("versions.jsonl"):
        if version["work_id"] in targets:
            versions[version["work_id"]].append(version)
    baseline_sequences={r["task_id"]:r["prior_event"] for r in items}
    screened_events={}
    for task in matching_logical("tasks.jsonl", {"task_id": set(baseline_sequences)}):
        tid=task["task_id"]
        if task["event_sequence"]==baseline_sequences[tid]:
            screened_events[tid]=task
        ledger.latest[tid] = task
    for item in items:
        tid, wid = item["task_id"], item["cited_work_id"]
        old = ledger.latest[tid]
        original=screened_events.get(tid)
        allowed_query_bookkeeping={"query_ids","supporting_record_ids","attempt_count","updated_at_utc","checkpoint_id","event_sequence"}
        if (not original or old["task_state"]!="needs_disambiguation" or
            any(original.get(k)!=old.get(k) for k in (original.keys()|old.keys())-allowed_query_bookkeeping) or
            not set(original["query_ids"])<=set(old["query_ids"]) or
            not set(original["supporting_record_ids"])<=set(old["supporting_record_ids"])):
            raise ValueError("Original cited-version task changed " + tid)
        evidence = read(OUT / (item["med_query"] + ".json"))
        issue = f"({item['issue']})" if item["issue"] else ""
        label_text = f"{item['journal']} {item['year']}, {item['volume']}{issue}, {item['pages']}"
        src = source(evidence, "MED:" + item["pmid"], "MED journal issue and pagination", label_text)
        matches = [v for v in versions[wid] if v["version_type"] == "version_of_record"
                   and (v.get("version_date") or "")[:4] == item["year"]
                   and v.get("identifiers", {}).get("pmid") == item["pmid"]]
        if len(matches) > 1:
            raise ValueError("Ambiguous publication record " + wid)
        if matches:
            vid = matches[0]["version_id"]
        else:
            vid = f"V-{id_prefix}-" + token(wid, "journal-issue", item["pmid"], item["year"], item["volume"], item["pages"])
            version = dict(version_id=vid, work_id=wid, version_type="version_of_record", version_date=item["year"],
                           identifiers={"pmid": item["pmid"], "doi": item["cited_doi"]}, source=src, url=src["url"],
                           file_records=[], verification_status="source_supported",
                           related_version_ids=[v["version_id"] for v in versions[wid]],
                           version_materialization="bibliographic_only", field_states={}, notes=label_text)
            versions[wid].append(ledger.add("versions", version))
        rid = f"MR-{id_prefix}-ISSUE-" + token(tid)
        note = item.get("decision_zh") or f"施引书目第 {item['position']} 项与 MED:{item['pmid']} 的题名、署名、年份、刊名、卷和首页相符。所引期刊发表记录为 {label_text}。"
        ledger.add("manual-reviews", dict(review_id=rid, run_id=run_id, review_type="original_cited_version_bibliography",
                   entity_id=item["citing_work_id"], reviewer="Codex 书目复核", recorded_at_utc=report["reviewed_at_utc"],
                   artifact=report_path.relative_to(ROOT).as_posix(), notes=note))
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
    if start == 128:
        from run15_supplement import research_sources
        supplement_inputs, supplement_queries = research_sources()
        inputs.update(supplement_inputs)
        lookups.update(supplement_queries)
    if start == 256:
        circuit = TEMP / "reports" / (RUN+"-circuit-reviews.json")
        inputs.add(circuit)
        awards=TEMP/"reports"/(RUN+"-publication-awards.json")
        inputs.add(awards)
        for name,checksum in read(awards)["input_receipts"].items():
            if digest(ROOT/name)!=checksum:raise ValueError("Funding evidence changed "+name)
            inputs.add(ROOT/name)
        for name, checksum in read(circuit)["input_receipts"].items():
            evidence=ROOT/name
            if digest(evidence)!=checksum:
                raise ValueError("Circuit evidence changed " + name)
            inputs.add(evidence)
            lookups.add(evidence)
    if start == 256:
        older=TEMP/"reports"/(RUN+"-older-journal-adjudications.json")
        screen=TEMP/"reports"/(RUN+"-older-journal-screen.json")
        for supplemental in (older,screen):
            inputs.add(supplemental)
            for name,checksum in read(supplemental)["input_receipts"].items():
                if digest(ROOT/name)!=checksum:raise ValueError("Older version source changed "+name)
                inputs.add(ROOT/name)
        lookups.update(OUT.glob("Q-RUN15-OLDER-ISSUES-*.json"))
    if start == 256:
        preprint_file=TEMP/"reports"/(RUN+"-preprint-reference-index.json")
        original_file=TEMP/"reports"/(RUN+"-original-preprint-bibliography.json")
        for supplemental in (preprint_file,original_file):
            inputs.add(supplemental)
            for name,checksum in read(supplemental)["input_receipts"].items():
                if digest(ROOT/name)!=checksum:raise ValueError("Preprint reference provenance changed "+name)
                inputs.add(ROOT/name)
        lookups.update(OUT.glob("Q-RUN15-SUPP-PREPRINT-220-*.json"))
        lookups.update(OUT.glob("Q-RUN15-SUPP-PPR-220-*.json"))
    if start == 384:
        natural=TEMP/"reports"/(RUN+"-natural-motion-reviews.json")
        components=TEMP/"reports"/(RUN+"-digital-component-page-coverage.json")
        previous_search=TEMP/"reports"/(RUN+"-digital-component-pages.json")
        for report_path in (natural,components,previous_search):
            inputs.add(report_path)
            for name,checksum in read(report_path)["input_receipts"].items():
                evidence=ROOT/name
                if digest(evidence)!=checksum:raise ValueError("Changed publication evidence " + name)
                inputs.add(evidence)
                if evidence.parent==OUT and evidence.name.startswith(("Q-RUN15-NATURAL-","Q-RUN15-P4-COMPONENTS-")):
                    lookups.add(evidence)
    if start == 512:
        variants=TEMP/"reports"/(RUN+"-historical-title-variants.json")
        inputs.add(variants)
        for name,h in read(variants)["input_receipts"].items():
            if digest(ROOT/name)!=h:raise ValueError("Title or original source record changed "+name)
            inputs.add(ROOT/name)
    if start==640:
        orcid_file=TEMP/"reports"/(RUN+"-orcid-byline-decisions.json")
        inputs.add(orcid_file)
        for name,h in read(orcid_file)["input_receipts"].items():
            if digest(ROOT/name)!=h:raise ValueError("Author-publication binding changed")
            evidence=ROOT/name;inputs.add(evidence)
            if evidence.parent==OUT and evidence.name.startswith("Q-RUN15-AUTHOR-ORCID-"):lookups.add(evidence)
    if start==896:
        course=TEMP/"reports"/(RUN+"-course-reviews.json")
        inputs.add(course)
        for name,h in read(course)["input_receipts"].items():
            evidence=ROOT/name
            if digest(evidence)!=h:raise ValueError("Course-control abstract source changed "+name)
            inputs.add(evidence);lookups.add(evidence)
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
    if start == 128:
        from run15_supplement import ISSUE_EXCEPTIONS, review_gap_tasks, review_open_versions
        side["gaps"] = review_gap_tasks(ledger)
        side["print_issue_exceptions"] = journal_issues(ledger, ISSUE_EXCEPTIONS)
        side["open_version_evidence"] = review_open_versions(ledger)
    if start == 256:
        side["circuit_entities_and_abstracts"] = register_abstracts(ledger,report_path=circuit,
            primary="Q-RUN15-CIRCUIT-EUROPEPMC-A1",run_id=RUN,id_prefix="R15")
        from run15_supplement import register_publication_awards
        side["publication_awards"] = register_publication_awards(ledger)
        side["older_issue_adjudications"] = journal_issues(ledger,older)
        from run15_supplement import review_preprint_index, correct_missing_issue_label
        side["original_preprint_references"] = review_preprint_index(ledger,preprint_file)
        side["missing_issue_display_corrections"] = correct_missing_issue_label(ledger)

    if start == 384:
        from run15_supplement import register_component_spans
        side["natural_entities_and_abstracts"]=register_abstracts(ledger,report_path=natural,
             primary="Q-RUN15-NATURAL-EUROPEPMC-A1",run_id=RUN,id_prefix="R15")
        side["digital_component_pages"]=register_component_spans(ledger,components)
    if start==512:
        from run15_supplement import retain_version_variants
        side["historical_title_variants"]=journal_issues(ledger,variants)
        retain_version_variants(ledger,variants)
    if start==640:
        from run15_supplement import register_author_identifiers
        side["orcid_publication_decisions"]=register_author_identifiers(ledger,orcid_file)
    if start==896:
        side["course_entities_and_abstracts"]=register_abstracts(ledger,report_path=course,
             primary="Q-RUN15-COURSE-EUROPEPMC-A1",run_id=RUN,id_prefix="R15")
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
        # Content-addressed historical shards stay available at their original paths on main.
        # Only the current partition manifest determines the active logical rows.
        install_files(stage,set(),current,guards,protected,relative)
    apply_batch(ledger.changes,added,result,outfile,allow_parallel_files=True,stage_publisher=install)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("start",type=int)
    register(parser.parse_args().start)
