"""Quarantine a publisher-asserted book DOI at a printed chapter position in the first seven CP15 batches."""
import argparse
from copy import deepcopy
from datetime import datetime, timedelta
import hashlib
import json
from pathlib import Path
import subprocess

from history_run10 import blobs
from integrate_run10_references import source
from run10_reference_records import doi
from search_run11_bibliography import OUT, ROOT, SCOPE, TEMP, digest, read, stamp, write
from storage import iter_part_lines, logical_parts, logical_paths, matching_logical, unpack

REPORT = TEMP / "reports/RUN-0013-chapter-regression.json"
RUN = "RUN-0013"
CP = "CP-0015"
PARENT = "W-R11-add120dc9ec69623b0fa"
BOOK = "W-R13-df35cd983ef666eb938a"
BOOK_KEY = "TempWR13df35cd983ef666eb938a"
BOOK_DOI = "10.1201/9781315120713"
OCC = "R-R13-8c062db60c5a90e726a9"
EDGE = "CE-R13-cd0a6aa677cb8a8bfb10"
DISC = "D-R13-1fc9a9eaaf73c7733b0c"
IDENTITY = "T-R13-IDENT-STINKBUGS-11"
REFERENCES = "T-references-" + BOOK
MANUAL = "MR-R13-CHAPTER-STINKBUGS-11"
DEP = "Q-RUN13-B00641-DEP-03-A1"
META = "Q-RUN13-ID-00513-01024-CR-3e75be35213ec43ea7f9-A1"
affected_work_ids = {PARENT, BOOK}
ready_for_canonical = True
NOTE = ("第 11 条所印目标为 Čokl、Laumann、Stritih 的书章 Substrate-borne vibratory communication，125–164 页。"
        "出版方在 Crossref 的条目上给出整书 DOI，登记目标是 Čokl、Borges 主编的文集。尚无独立书目来源给出该章节的标识符。")
GATE = "该文集的唯一历史发现关系来自错配的章节位置。须取得独立、符合冻结作用域的发现路径后才可恢复其参考文献递归任务。"


def input_queries():
    return set()


def filtered_rows(repo, rev, get, manifest, dataset, terms):
    name = dataset + ".jsonl"
    relative = "temp/" + name
    active = {"temp/" + p["path"]: p for p in manifest[name]["parts"]} if name in manifest else {relative: {'path': name}}
    expressions = [arg for t in terms for arg in ("-e", t)]
    proc = subprocess.run(["git", "-C", str(repo), "grep", "-l", "-F", *expressions, rev, "--",
                           relative, "temp/partitions/" + dataset], capture_output=True, encoding="utf8")
    if proc.returncode not in (0, 1):
        raise RuntimeError(proc.stderr)
    files = {s.split(":", 1)[1] for s in proc.stdout.splitlines()}
    needles = [t.encode() for t in terms]
    return [json.loads(line) for path in sorted(files & active.keys()) for line in unpack(get(rev, path), active[path]).splitlines()
            if any(needle in line for needle in needles)]


def prepare(repo, ref, regression_proof):
    if REPORT.exists():
        raise ValueError("Existing regression report")
    screen = read(regression_proof)
    rev = screen["bound_commit"]
    subprocess.run(["git", "-C", str(repo), "merge-base", "--is-ancestor", rev, ref], check=True)
    if (screen["parents"], screen["raw_candidate_positions"], screen["canonical_positions_checked"],
            screen["metadata_receipts_scanned"], screen["broad_book_type_or_title_variant_candidates"]) != (896,98,98,932,1):
        raise ValueError("Unexpected seven-batch screening scope")
    with blobs(repo) as get:
        inputs = {}
        def artifact(path):
            data = get(rev,path)
            inputs[path] = hashlib.sha256(data).hexdigest()
            return json.loads(data)
        rq, mq = (artifact("temp/query-results/" + q + ".json") for q in (DEP,META))
        if any(q["status"] != "success" or q["source_id"] != "crossref" for q in (rq,mq)):
            raise ValueError("Registry inputs failed")
        parent, = [r for r in rq["records"] if doi(r["DOI"]) == "10.1007/s00359-018-1271-3"]
        refrow = parent["reference"][10]
        bookmeta, = [r for r in mq["records"] if doi(r.get("doi")) == BOOK_DOI]
        literal = refrow["unstructured"]
        if (refrow["key"] != "1271_CR11" or refrow["doi-asserted-by"] != "publisher" or doi(refrow["DOI"]) != BOOK_DOI
                or BOOK_DOI in literal or refrow["volume-title"] not in literal.partition("In:")[2]
                or not literal.startswith("Čokl A, Laumann RA, Stritih N (2017) Substrate-borne vibratory communication.")
                or "Čokl A, Borges M (eds)" not in literal or "125–164" not in literal
                or bookmeta["document_type"] != "edited-book" or bookmeta["title"] != "Stink Bugs" or bookmeta.get("authors")):
            raise ValueError("Re-examine primary bibliographic evidence")
        transactions = []
        for start in range(1,897,128):
            f = f"temp/reports/RUN-0013-canonical/{start:05}-{start+127:05}.json"
            t = artifact(f)
            if t["starting_index"] != start-1 or t["next_index"] != start+127:
                raise ValueError("Ordered canonical slices changed")
            transactions.append(f)
        manifest = json.loads(get(rev,"temp/partitions/manifest.json"))["datasets"]
        def rows(ds,*terms):
            return filtered_rows(repo,rev,get,manifest,ds,terms)
        occurrence, = [r for r in rows("reference-occurrences",OCC,BOOK) if r["cited_work_id"] == BOOK or r["occurrence_id"] == OCC]
        edge, = [r for r in rows("citation-edges",EDGE,BOOK_KEY) if r["cited_key"] == BOOK_KEY]
        works = rows("works",BOOK)
        work, = [w for w in works if w["work_id"] == BOOK]
        downstream = [w["work_id"] for w in works if w["work_id"] != BOOK and any(s["to_entity_id"]==BOOK for s in w["discovery_path"])]
        paths = [r for r in rows("discovery-paths",BOOK) if any(s["to_entity_id"]==BOOK for s in r["steps"])]
        path, = paths
        inherited = [r for r in rows("tasks",REFERENCES,IDENTITY,OCC) if r["task_id"] == REFERENCES]
        last = max(inherited,key=lambda r:r["event_sequence"])
        if (occurrence["occurrence_id"]!=OCC or occurrence["cited_work_id"]!=BOOK or occurrence["citing_work_id"]!=PARENT
                or occurrence["raw_reference"]!=literal or occurrence["raw_fingerprint"]!=hashlib.sha256(literal.encode()).hexdigest()
                or edge["edge_id"]!=EDGE or edge["occurrence_ids"]!=[OCC] or path["discovery_id"]!=DISC or downstream
                or work["discovery_path"]!=path["steps"] or path["steps"][-1]["from_entity_id"]!=PARENT
                or not path["source_supported_relation"] or last["task_state"]!="pending"):
            raise ValueError("Unexpected pre-correction graph")
        item = dict(occurrence_id=OCC, edge_id=EDGE, historical_edge_id=EDGE, citing_work_id=PARENT, source_query_id=DEP, source_query=DEP,
            registry_query_id=META, reference_position=11, reference_key=refrow["key"], raw_reference_sha256=occurrence["raw_fingerprint"],
            printed_literal=literal, printed_chapter_title="Substrate-borne vibratory communication",
            printed_chapter_authors=["Čokl A","Laumann RA","Stritih N"], printed_book_editors=["Čokl A","Borges M"], year=2017,
            printed_container=refrow["volume-title"], printed_pages="125–164", first_page=refrow["first-page"], printed_edition=refrow["edition"],
            historical_target_work_id=BOOK, historic_registry_candidate_ids=occurrence["candidate_ids"], supported_chapter_identifiers=[],
            registry_doi=BOOK_DOI, doi_printed_in_literal=False, doi_asserted_by=refrow["doi-asserted-by"], registered_type=bookmeta["document_type"],
            registered_title=bookmeta["title"], registered_authors=bookmeta["authors"], previous_occurrence_status=occurrence["verification_status"],
            new_occurrence_status="conflicting", new_occurrence_target=None, remaining_edge_occurrences=[],
            previous_edge_status=edge["verification_status"], new_edge_status="conflicting", interpretation=NOTE)
        admission = dict(work_id=BOOK, work_key=work["work_key"], reference_task_id=REFERENCES, identity_task_id=IDENTITY, discovery_id=DISC,
            historical_edge_id=EDGE, new_work_in_run=BOOK.startswith("W-R13-"), stored_discovery_paths=len(paths), independent_supported_paths=0,
            downstream_works=downstream, previous_reference_state=last["task_state"], previous_reference_event=last["event_sequence"],
            original_unknown_since_utc=last["unknown_since_utc"], original_deadline_at_utc=last["deadline_at_utc"],
            new_reference_state="needs_disambiguation", new_source_supported_relation=False, required_evidence=GATE)
    write(REPORT,dict(run_id=RUN,checkpoint_id=CP,scope_id=SCOPE,reviewed_at_utc=stamp(), independently_read_commit=rev,
        input_receipts=inputs, checked_canonical_transactions=transactions, items=[item], admission_review=[admission],
        screening=dict(parent_works=896, matched_source_positions=98, canonical_positions_checked=98, crossref_registry_receipts_checked=932,
            independent_asserted_chapter_positions=18, matching_chapter_endpoints=11, unassigned_chapter_positions=7,
            confirmed_book_endpoint_conflicts=1, broad_book_type_or_title_variant_candidates=1, new_external_requests=0,
            manual_reviews_for_screening=0), correction_counts=dict(substantive_position_reviews=1, unsupported_old_container_endpoints=1,
            unsupported_old_edges=1, book_routes_withdrawn=1, downstream_works=0, newly_created_works=0,newly_confirmed_chapter_dois=0,version_ticket_decisions=0)))
    print(digest(REPORT),REPORT,flush=True)


def matching_unindexed(dataset, field, value):
    # Both identifiers here contain literal ASCII in historical JSON transport.
    needle = value.encode("ascii")
    for part in logical_parts(dataset + ".jsonl"):
        for line in iter_part_lines(TEMP, part):
            if needle in line:
                row = json.loads(line)
                if row.get(field) == value:
                    yield row


def register(canonical):
    report = read(REPORT)
    for name, fingerprint in report["input_receipts"].items():
        path = ROOT / name
        if digest(path) != fingerprint:
            raise ValueError("Regression input changed " + name)
        canonical.input_paths.add(path)
    canonical.input_paths.add(REPORT)
    item, = report["items"]
    def one(dataset, field, identifier):
        if identifier in canonical.changes[dataset]:
            return canonical.changes[dataset][identifier][1]
        rec, = matching_logical(dataset+".jsonl",{field:{identifier}})
        return rec
    occ = one("reference-occurrences","occurrence_id",OCC)
    edge = one("citation-edges","edge_id",EDGE)
    book = one("works","work_id",BOOK)
    membership = one("discovery-paths","discovery_id",DISC)
    active = canonical.adds["tasks"].get(REFERENCES) or canonical.latest.get(REFERENCES)
    identity = canonical.adds["tasks"].get(IDENTITY) or canonical.latest.get(IDENTITY)
    if not active:
        raise ValueError("Missing inherited book reference gate")
    if (occ["cited_work_id"] is None and occ["verification_status"]=="conflicting" and edge["verification_status"]=="conflicting"
            and not edge["occurrence_ids"] and not membership["source_supported_relation"] and book["discovery_path"]==membership["steps"]
            and active["task_state"]=="needs_disambiguation" and identity and identity["task_state"]=="needs_disambiguation"):
        repeated = canonical.adds["manual-reviews"].get(MANUAL) or next(matching_unindexed("manual-reviews","review_id",MANUAL),None)
        if not repeated:
            raise ValueError("Missing historical manual correction")
        return dict(already_registered=True,reviewed_items=0, additional_external_requests=0, version_ticket_decisions=0)
    other_edges = [r for r in matching_unindexed("citation-edges","cited_key",BOOK_KEY)
                   if r["edge_id"]!=EDGE and r["verification_status"] in ("source_supported","verified")]
    alternate = [r for r in matching_logical("discovery-paths.jsonl",{"work_id":{BOOK}})
                 if r["discovery_id"]!=DISC and r["source_supported_relation"]]
    # Detect any new dependent discovery path created between the reviewed boundary and registration.
    token = ('"to_entity_id":"'+BOOK+'"').encode()
    for filename in logical_paths("discovery-paths.jsonl"):
        with filename.open("rb") as handle:
            if any(token in line and json.loads(line)["work_id"]!=BOOK for line in handle):
                raise ValueError("New downstream discovery path requires review")
    if (other_edges or alternate or identity or occ["cited_work_id"] != BOOK or occ["raw_fingerprint"] != item["raw_reference_sha256"]
            or edge["occurrence_ids"] != [OCC] or book["discovery_path"] != membership["steps"] or not membership["source_supported_relation"]
            or membership["steps"][-1]["from_entity_id"]!=PARENT or active["task_state"]!="pending"):
        raise ValueError("Partial correction or newly independent support requires review")
    def alter(ds,row,fn):
        updated=deepcopy(row)
        fn(updated)
        canonical.modify(ds,row,updated)
    meta=source(read(OUT/(META+".json")),BOOK_DOI,"Registered edited book; printed bibliography position 11 identifies a chapter",NOTE)
    def mark_occ(r):
        r.update(cited_work_id=None,identity_confidence="ambiguous",verification_status="conflicting",
                 candidate_ids=[],failure_reason="printed_chapter_vs_publisher_asserted_container_doi")
        r["source"]["evidence_locator"].extend(meta["evidence_locator"])
    def mark_edge(r):
        r.update(occurrence_ids=[],verification_status="conflicting")
        r["discovery_sources"].append(meta)
    def mark_book(r):
        r["discovery_path"][-1]["verification_status"]="conflicting"
        r["review_condition"]=((r.get("review_condition") or "")+" "+GATE).strip()
    def mark_path(r):
        r["source_supported_relation"]=False
        r["steps"][-1]["verification_status"]="conflicting"
    for ds,row,fn in (("reference-occurrences",occ,mark_occ),("citation-edges",edge,mark_edge),("works",book,mark_book),("discovery-paths",membership,mark_path)):
        alter(ds,row,fn)
    qids=[DEP,META]
    artifact=REPORT.relative_to(ROOT).as_posix()
    canonical.add("manual-reviews",dict(review_id=MANUAL,run_id=RUN,review_type="printed_chapter_container_mismatch",
        entity_id=PARENT,reviewer="Codex 书目位置复核",recorded_at_utc=report["reviewed_at_utc"],artifact=artifact,notes=NOTE))
    ticket=canonical.task(IDENTITY,PARENT,"reference_identity",NOTE,"needs_disambiguation",qids,source_id="crossref")
    first=datetime.fromisoformat(report["reviewed_at_utc"])
    ticket.update(field_path="reference_occurrences."+OCC+".cited_work_id",review_task_id=IDENTITY,unknown_since_utc=report["reviewed_at_utc"],
        deadline_at_utc=(first+timedelta(hours=24)).isoformat().replace("+00:00","Z"),cursor="verify_chapter_identity_from_bibliographic_sources")
    ticket["normalized_parameters"]=dict(occurrence_id=OCC,printed_title=item["printed_chapter_title"],printed_pages=item["printed_pages"],
        previous_indexed_work_id=BOOK,rejected_container_doi=BOOK_DOI,candidate_ids=[],position=11)
    ticket["supporting_record_ids"]=list(dict.fromkeys([*ticket["supporting_record_ids"],OCC,EDGE,MANUAL,DISC]))
    gate=canonical.task(REFERENCES,BOOK,active["task_type"],GATE,"needs_disambiguation",qids,source_id=active["source_id"])
    if any(gate.get(k)!=active.get(k) for k in ("unknown_since_utc","deadline_at_utc","created_at_utc","cursor")):
        raise ValueError("Inherited reference task clock or cursor changed")
    gate["normalized_parameters"].update(admission_review_task_id=IDENTITY, historical_edge_id=EDGE, discovery_id=DISC,
                                        requires_independent_admission=True)
    gate["supporting_record_ids"]=list(dict.fromkeys([*gate["supporting_record_ids"],OCC,EDGE,DISC,MANUAL,IDENTITY]))
    return dict(stage="P3",reviewed_items=1,screened_positions=98,new_reference_identity_tasks=1,updated_reference_admission_gates=1,
        current_supported_position_delta=-1,current_supported_edge_delta=-1,current_supported_run13_discovery_delta=-1,
        new_work_record_delta=0,newly_confirmed_chapter_dois=0, version_ticket_decisions=0,additional_external_requests=0)


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repository",type=Path)
    parser.add_argument("ref")
    parser.add_argument("regression_proof",type=Path)
    a=parser.parse_args()
    prepare(a.repository,a.ref,a.regression_proof)
