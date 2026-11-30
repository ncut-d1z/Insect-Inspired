"""Bind original-version adjudications and secondary catalogue checks to their existing tasks."""
from collections import Counter
from pathlib import Path
from run10_reference_records import token
from run15_frontier import RUN, CP
from search_run11_bibliography import OUT, ROOT, TEMP, digest, read, stamp, write
from storage import matching_logical

REPORTS = TEMP / "reports"
GAPS = REPORTS / (RUN + "-gap-rechecks")
GAP_SUMMARY = REPORTS / (RUN + "-gaps-reviewed.json")
ISSUE_EXCEPTIONS = REPORTS / (RUN + "-printed-issue-exceptions.json")
CHEONG = REPORTS / (RUN + "-cheong-v1.json")


def summarize_gaps():
    paths = sorted(GAPS.glob("[0-9]*.json"))
    inputs = {}
    original = []
    for path in paths:
        part = read(path)
        if part["starting_index"] != len(original):
            raise ValueError("Discontinuous empty-bibliography list")
        original.extend(part["items"])
        inputs[path.relative_to(ROOT).as_posix()] = digest(path)
    if len(original) != 512 or len({r["task_id"] for r in original}) != 512:
        raise ValueError("Missing or duplicate inherited empty-bibliography task")
    narrow = GAPS / "narrowed.json"
    extra = {r["task_id"]: r for r in read(narrow)["items"]}
    if set(extra) != {r["task_id"] for r in original if r["outcome"] == "catalogue_incomplete"}:
        raise ValueError("Incomplete secondary catalogue review")
    inputs[narrow.relative_to(ROOT).as_posix()] = digest(narrow)
    last = GAPS / "erratum-complete.json"
    for row in read(last)["items"]:
        prior = extra[row["task_id"]]
        if prior["outcome"] != "catalogue_incomplete" or row["prior_individual_query"] != prior["catalogue_query"]:
            raise ValueError("Unexpected follow-up to the single unsigned erratum")
        extra[row["task_id"]] = row
    inputs[last.relative_to(ROOT).as_posix()] = digest(last)
    items = []
    for old in original:
        row = {**old, **extra.get(old["task_id"], {})}
        row["review_queries"] = list(dict.fromkeys([old["catalogue_query"],*([row["prior_individual_query"]] if row.get("prior_individual_query") else []),row["catalogue_query"],*row["list_queries"]]))
        items.append(row)
    counts = dict(inherited=512, reviewed=len(items), individually_narrowed=len(extra),
                  outcomes=dict(Counter(r["outcome"] for r in items)),
                  recovered_parents=sum(bool(r["positions"]) for r in items),
                  recovered_positions=sum(r["positions"] for r in items), original_bibliographies_verified_complete=0)
    write(GAP_SUMMARY,dict(run_id=RUN,checkpoint_id=CP,scope_id="SCOPE-0001",reviewed_at_utc=stamp(),
                           items=items,counts=counts,input_receipts=inputs))
    print(counts,flush=True)


def research_sources():
    # Early unsuccessful attempts and locally reused historical sources retain separate provenance.
    inputs = {CHEONG, ISSUE_EXCEPTIONS, GAP_SUMMARY}
    stack = list(inputs)
    while stack:
        path = stack.pop()
        for name, expected in read(path).get("input_receipts",{}).items():
            item = ROOT / name
            if digest(item) != expected:
                raise ValueError("Supplementary evidence digest changed " + name)
            if item not in inputs:
                inputs.add(item)
                if item.parent == GAPS:
                    stack.append(item)
    attempts = {p for p in OUT.glob("Q-RUN15-*.json") if p.name.startswith(("Q-RUN15-GAP-","Q-RUN15-P4-CHEONG-","Q-RUN15-P4-TAKEMURA-"))}
    return inputs | attempts, attempts


def load_tasks(ledger,ids):
    ids=set(ids)
    rows={t["task_id"]:t for t in matching_logical("tasks.jsonl",{"task_id":ids})}
    if rows.keys()!=ids:
        raise ValueError("A supplementary research task is missing")
    ledger.latest.update(rows)
    return rows


def review_gap_tasks(ledger):
    doc=read(GAP_SUMMARY)
    old=load_tasks(ledger,(r["task_id"] for r in doc["items"]))
    for r in doc["items"]:
        t=old[r["task_id"]]
        if r["positions"]:
            raise ValueError("Register recovered bibliography positions before changing this task")
        reason={
            "index_does_not_report_references":"MED 记录已唯一对应，目录未给出可用参考文献标志。继续查找其他书目来源。",
            "no_unique_supported_match":"按题名、年份和 DOI 或第一作者核查后，MED 仍无唯一可归属记录。保留原书目复查。",
            "catalogue_incomplete":"来源分页或查询未完成，保留可重查条件。",
            "matched_list_empty":"同一出版记录的索引列表返回零项，原始参考文献列表仍待核实。",
            "list_unreconciled":"索引列表或页序尚未核实，继续追踪该来源。"
        }[r["outcome"]]
        event=ledger.task(t["task_id"],t["entity_id"],t["task_type"],reason,t["task_state"],r["review_queries"])
        event["normalized_parameters"].update(run15_gap_outcome=r["outcome"],run15_gap_report=GAP_SUMMARY.relative_to(ROOT).as_posix())
        if any(event.get(k)!=t.get(k) for k in ("unknown_since_utc","deadline_at_utc")):
            raise ValueError("Reference task clock changed")
    return doc["counts"]


def review_open_versions(ledger):
    doc=read(ISSUE_EXCEPTIONS)
    focus=read(CHEONG)
    undecided=[r for r in doc["items"] if not r["version_supported"]]
    tids={r["task_id"] for r in undecided}|{focus["task_id"]}
    current=load_tasks(ledger,tids)
    def add(tid,note,qids,path,when,disposition):
        prev=current[tid]
        if prev["task_state"]!="needs_disambiguation":
            raise ValueError("Version task has already changed " + tid)
        rid="MR-R15-OPEN-"+token(tid)
        ledger.add("manual-reviews",dict(review_id=rid,run_id=RUN,review_type="original_cited_version_bibliography",
            entity_id=prev["entity_id"],reviewer="Codex 施引书目复核",recorded_at_utc=when,artifact=path.relative_to(ROOT).as_posix(),notes=note))
        event=ledger.task(tid,prev["entity_id"],prev["task_type"],note,prev["task_state"],qids,source_id=prev["source_id"])
        event["normalized_parameters"].update(run15_version_review=path.relative_to(ROOT).as_posix(),review_disposition=disposition)
        event["supporting_record_ids"]=list(dict.fromkeys([*event["supporting_record_ids"],rid]))
        if any(event.get(k)!=prev.get(k) for k in ("unknown_since_utc","deadline_at_utc")):
            raise ValueError("Version task clock changed")
        return event
    for r in undecided:
        add(r["task_id"],r["decision_zh"],r["evidence_queries"],ISSUE_EXCEPTIONS,doc["reviewed_at_utc"],r["disposition"])
    keys=("original_reference_query","target_public_version_history")
    ev=add(focus["task_id"],focus["decision_zh"],[focus[k] for k in keys],CHEONG,focus["reviewed_at_utc"],"preprint_medium_supported_revision_pending")
    ev["normalized_parameters"].update(citing_revision="v1",original_reference_position=121,printed_medium="bioRxiv")
    return dict(manual_review_items=len(tids),pending=len(tids),original_preprint_reference_relocated=1)


if __name__=="__main__":
    summarize_gaps()


def register_publication_awards(ledger):
    from copy import deepcopy
    from integrate_run10_references import source
    from storage import iter_logical
    report_path=REPORTS/(RUN+"-publication-awards.json")
    doc=read(report_path);case=doc["decision"];wid=case["work_id"];pid=case["project_id"]
    project=next(p for p in iter_logical("projects.jsonl") if p["project_id"]==pid)
    if project["grant_id"]!=case["grant_id"] or project["project_relation"]!="funding_acknowledgment" or wid in project["output_work_ids"]:
        raise ValueError("Project funding relation already present or identity changed")
    cited=[]
    for qid in case["query_ids"]:
        q=read(OUT/(qid+".json"))
        sid=q["source_id"];identifier="MED:"+case["pmid"] if sid=="europepmc" else case["doi"]
        src=source(q,identifier,"Publication funding metadata",case["project_identity_support"])
        for loc in src["evidence_locator"]:
            cited.append({**loc,"version_id":case["version_id"]})
    rid="ER-R15-"+token(wid,pid,"funded_by")
    if any(r["from_id"]==wid and r["to_id"]==pid and r["relation_type"]=="funded_by" for r in iter_logical("project-relations.jsonl")):
        raise ValueError("Duplicate Work-to-funder relation")
    ledger.add("project-relations",dict(relation_id=rid,relation_type="funded_by",from_id=wid,to_id=pid,
            valid_from=None,valid_to=None,verification_status="source_supported",evidence_locator=cited,work_id=wid))
    updated=deepcopy(project)
    updated["output_work_ids"].append(wid)
    updated["evidence_locator"].extend(cited)
    ledger.modify("projects",project,updated)
    label=report_path.relative_to(ROOT).as_posix();mid="MR-R15-AWARD-"+token(wid,pid)
    ledger.add("manual-reviews",dict(review_id=mid,run_id=RUN,review_type="publication_funding_cross_source",
        entity_id=wid,reviewer="Codex 书目资助核对",recorded_at_utc=doc["observed_at_utc"],artifact=label,
        notes=case["project_identity_support"]+case["evidence_boundary"]+case["ambiguity"]))
    tid="T-affiliations_projects-"+wid;current=load_tasks(ledger,[tid])[tid]
    event=ledger.task(tid,wid,"affiliations_projects",case["evidence_boundary"]+case["ambiguity"],current["task_state"],case["query_ids"])
    event["supporting_record_ids"]=list(dict.fromkeys([*event["supporting_record_ids"],rid,mid]))
    event["normalized_parameters"].update(verified_funding_award=case["grant_id"],publication_award_report=label,
             unresolved_award_number=[case["ambiguous_reported"],case["ambiguous_registered"]])
    return doc["counts"]

def review_preprint_index(ledger,path):
    r=read(path);owner=r["owner"];tid=owner["task_id"];prior=load_tasks(ledger,[tid])[tid]
    if r["matched_index_positions"] or not r["complete_index_page"]:raise ValueError("Review newly visible original preprint positions")
    earlier=read(REPORTS/(RUN+"-original-preprint-bibliography.json"))
    qids=[r["exact_catalogue_query"],*r["reference_queries"],earlier["reference_query"]]
    reason="bioRxiv v1 的题名和日期已核对；同一预印本在 Europe PMC 的 PPR 独立参考文献列表返回零条，原始书目仍待核实。"
    event=ledger.task(tid,owner["work_id"],"references",reason,prior["task_state"],qids)
    event["normalized_parameters"].update(verified_preprint_catalogue=r["source_identifier"],preprint_reference_report=path.relative_to(ROOT).as_posix())
    return dict(original_preprint_identified=1,independent_index_lists_checked=1,recovered_bibliographies=0)

def correct_missing_issue_label(ledger):
    from copy import deepcopy
    from storage import iter_logical
    # Reuse the MED and publisher comparisons that supported the printed volume and discussion pages.
    reviewed=read(ISSUE_EXCEPTIONS)
    item=next(r for r in reviewed["items"] if r.get("pmid")=="8993394")
    if item["issue"] is not None:raise ValueError("Expected a publication without an indexed issue")
    original=next(v for v in iter_logical("versions.jsonl") if v["version_id"]=="V-R15-508dee7e72e07aa1e859")
    if original["work_id"]!=item["cited_work_id"] or original["identifiers"]["pmid"]!=item["pmid"]:raise ValueError("Unexpected original issue target")
    new=deepcopy(original);old_label="805(None)";volume="805"
    if old_label not in new["notes"]:raise ValueError("Unexpected missing-issue display format")
    new["notes"]=new["notes"].replace(old_label,volume)
    for loc in new["source"]["evidence_locator"]:
        loc["evidence_note"]=loc["evidence_note"].replace(old_label,volume)
    ledger.modify("versions",original,new)
    return 1
