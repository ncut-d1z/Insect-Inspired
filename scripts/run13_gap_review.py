"""Bind all inherited CP14 empty-list reviews and the selected bibliographic abstracts to their receipts."""
from collections import defaultdict
from copy import deepcopy
from hashlib import sha256

from run10_reference_records import doi, identifiers, norm, token
from run11_source_limits import private_directory
from run13_gap_notes import NOTES
from run13_gap_search import CP, INVENTORY, RUN
from run13_gap_titles import CACHE
from search_run11_bibliography import OUT, ROOT, SCOPE, TEMP, digest, read, stamp, write
from storage import iter_logical

REPORT = TEMP / "reports/RUN-0013-gap-reviewed.json"
FOCAL = "Q-RUN13-GAP-FOCAL-A1"
REGISTRY = "Q-RUN13-GAP-REGISTER-DOI-A1"
MED_REGISTRY = "Q-RUN13-GAP-REGISTER-MED-A1"


def input_queries():
    return {p for p in OUT.glob("Q-RUN13-GAP-*.json")}


def checked_name(old, surname):
    return any(norm(value).endswith(norm(surname)) for value in (old.get("family_name"),old.get("display_name")) if value and surname)


def scientific(focal,registry):
    texts=read(private_directory(RUN)/"gap-focal-abstracts.json")
    if set(texts)!=set(NOTES):raise ValueError("Changed abstract set")
    rows=focal["records"]
    works={r["work_id"]:r for r in rows}
    holdings={w["work_id"]:w for w in iter_logical("works.jsonl") if w["work_id"] in works}
    versions=defaultdict(list)
    for v in iter_logical("versions.jsonl"):
        if v["work_id"] in works:
            target=works[v["work_id"]]
            expected={"MED:"+target["id"]}
            if target.get("doi"):expected.add(doi(target["doi"]))
            if expected.issubset(identifiers(v)):versions[v["work_id"]].append(v["version_id"])
    outcome=[]
    for r in rows:
        wid=r["work_id"]; w=holdings[wid];pmid=r["id"]
        if len(versions[wid])!=1 or w["abstract_items"]:raise ValueError("Changed version/abstract "+wid)
        byline=[a["fullName"] for a in r["authors"]]
        ordered=len(w["authors"])==len(r["authors"]) and all(checked_name(a,b["lastName"]) for a,b in zip(w["authors"],r["authors"]))
        if not ordered and pmid!="12116993":raise ValueError("Unexpected byline discrepancy "+pmid)
        sources=[FOCAL]; alternative=None
        if pmid=="12116993":
            deposited,=[item for item in registry["records"] if doi(item["DOI"])==doi(r["doi"])]
            alternative=[a["family"] for a in deposited["author"]]
            if alternative!=["Smallwood","Cobo-Lewis"] or [a["lastName"] for a in r["authors"]]!=alternative[::-1]:
                raise ValueError("The cross-source byline conflict changed")
            sources += [REGISTRY,MED_REGISTRY]
        af=[{"source_byline_position":rank,"deposited_byline":a["fullName"],"affiliation":aff}
            for rank,a in enumerate(r["authors"],1) for aff in a.get("affiliations",[]) if aff]
        note=NOTES.get(pmid)
        if note and (sha256(texts[pmid].encode()).hexdigest()!=note[0] or note[0]!=r["abstract_sha256"]):
            raise ValueError("Abstract differs from selected evidence "+pmid)
        outcome.append(dict(work_id=wid,work_key=r["work_key"],version_id=versions[wid][0],pmid=pmid,doi=doi(r.get("doi")) or None,
            title=r["title"],query_ids=sources,byline=byline,prior_author_order=[a.get("display_name") for a in w["authors"]],
            byline_decision="matches_existing_author_order" if ordered else "cross_source_author_order_conflict",
            conflicting_crossref_byline=alternative,publication_affiliations=af,deposited_awards=r.get("grants",[]),
            abstract=dict(sha256=note[0],summary_zh=note[1],species_or_material=note[2],task=note[3],signal=note[4],boundary=note[5]) if note else None))
    return outcome


def prepare():
    if REPORT.exists():return
    inv=read(INVENTORY);cache=read(CACHE)
    historical={p["work_id"]:p for p in cache["items"]}
    inputs={**inv["input_receipts"],**cache["input_receipts"]}
    for path in (INVENTORY,CACHE,*input_queries()):inputs[path.relative_to(ROOT).as_posix()]=digest(path)
    queries={p.stem:read(p) for p in input_queries()}
    rel,=[q for k,q in queries.items() if "-RELATION-MELTZOFF-" in k]
    alt,=[q for k,q in queries.items() if "-ALTERNATE-MELTZOFF-" in k]
    better,=[r for r in queries[REGISTRY]["records"] if r["DOI"]=="10.1126/science.198.4312.75"]
    old,=[r for r in queries[REGISTRY]["records"] if r["DOI"]=="10.1126/science.897687"]
    if any(r.get("commentCorrectionList") for r in rel["records"]) or (old["page"],better["page"])!=("74-78","75-78") or len(better["reference"])!=9 or alt["returned_count"]!=9:
        raise ValueError("Re-review the alternate Meltzoff version before registration")
    focused=scientific(queries[FOCAL],queries[REGISTRY])
    items=[]
    for p in inv["items"]:
        wid=p["work_id"]; titles={norm(t) for t in [p["title"],*p["title_variants"]] if t}
        owner_q=[q for k,q in queries.items() if k!=FOCAL and any(o["work_id"]==wid for o in q["owners"])]
        checks=[];candidates=[]; matched_ids=set()
        for q in sorted(owner_q,key=lambda r:r["query_id"]):
            qid=q["query_id"]
            fields=[]
            for row in q.get("records",[]):
                if "-OA-" in qid:
                    if row.get("work_id")==wid:
                        fields.append(dict(identifier=row["source_identifier"],observed_reference_positions=len(row["reference_ids"])))
                        if row["reference_ids"]:raise ValueError("Review newly admissible positions "+wid)
                    elif row.get("work_id") is None and norm(row.get("parent_title")) in titles:
                        candidates.append(dict(query_id=qid,reason="alternate_identifier_requires_version_review",
                            alternate_doi=row.get("doi"),alternate_openalex=row.get("source_identifier"),
                            observed_reference_positions=len(row["reference_ids"]),source_target_identifiers=row["reference_ids"]))
                if "-EP-DOI-" in qid and row.get("work_id")==wid:
                    fields.append(dict(identifier="MED:"+row["id"],has_references=row["has_references"]))
                if "-TITLES-" in qid and wid in row.get("exact_title_candidates",[]):
                    fields.append(dict(candidate_pmid=row["id"],candidate_year=row.get("pub_year"),catalogue_has_references=row["has_references"],
                                    identity_basis="title_and_query_year"))
            checks.append(dict(query_id=qid,source_id=q["source_id"],http_status=q.get("http_status"),status=q["status"],matched_records=fields))
            if fields:matched_ids.add(qid)
        previous=historical[wid]["prior_metadata"]
        if any(s["parent_list_positions"] and s["matched_identifiers"] for s in previous):raise ValueError("Unexpected recoverable historical list")
        for s in previous:
            if s["parent_list_positions"]:
                candidates.append(dict(query_id=s["query_id"],reason="same_title_different_publication_doi_and_year",
                    candidate_identifiers=s["reported_identifiers"],observed_reference_positions=s["parent_list_positions"]))
        reason="所查来源未提供可归属此版本的参考文献列表。保留其他出版书目来源复查。"
        if candidates:reason="同题或替代标识的记录须先核对版本，候选条目尚不能归属此版本。"
        if p["work_key"]=="Meltzoff1977":
            candidates += [dict(query_id=q,alternate_doi=better["DOI"],alternate_pmid="17741897",observed_reference_positions=9,
                reason="same_authors_date_volume_issue_but_two_distinct_doi_pmid_records_and_different_start_pages") for q in (REGISTRY,alt["query_id"])]
            reason="同题同作者同期记录分别使用 PMID 897687 和 17741897。两来源起页分别为 74 与 75，未找到明确版本关系。两套候选名单保留原来源。"
        if not checks or not any(c["status"]=="success" for c in checks):raise ValueError("Incomplete alternate lookup "+wid)
        items.append(dict(work_id=wid,work_key=p["work_key"],task_id=p["task_id"],prior_position=p["position"],
            prior_batch=p["source_batch"],prior_source_query_ids=sorted({s["query_id"] for s in p["prior_sources"] if s.get("query_id")}),
            historical_identity_query_ids=sorted({s["query_id"] for s in previous}),source_evidence=checks,
            source_identity_matches=len(matched_ids),candidate_lists_or_identifiers=candidates,
            review_basis="new_alternative_queried",bibliography_outcome="unverified_current_version_list",next_action=reason))
    counts=dict(reviewed_parents=len(items),alternate_lookup_parents=len(items),prior_identity_receipt_parents=len(historical),
        reused_decisive_parent_lists=0,no_usable_lookup_basis=0,recovered_parents=0,recovered_positions=0,
        recovered_works=0,recovered_edges=0,remaining_empty_parents=len(items),
        parents_with_candidate_list_positions=sum(any(s.get("observed_reference_positions",0)>0 for s in r["candidate_lists_or_identifiers"]) for r in items),
        external_queries=len(queries),reviewed_abstracts=sum(bool(r["abstract"]) for r in focused),checked_bylines=len(focused),
        checked_byline_positions=sum(len(r["byline"]) for r in focused),
        matched_author_order=sum(r["byline_decision"]=="matches_existing_author_order" for r in focused),
        conflicting_author_order=sum(r["byline_decision"]=="cross_source_author_order_conflict" for r in focused),
        deposited_affiliation_strings=sum(len(r["publication_affiliations"]) for r in focused),
        deposited_grant_identifiers=sum(len(r["deposited_awards"]) for r in focused),
        new_confirmed_projects=0,new_eligible_assessments=0)
    if len(items)!=310 or len(focused)!=8:raise ValueError("Changed CP14 cohort")
    write(REPORT,dict(run_id=RUN,checkpoint_id=CP,scope_id=SCOPE,reviewed_at_utc=stamp(),counts=counts,input_receipts=inputs,
            focused_reviews=focused,items=items))
    print(counts,flush=True)


def register(ledger):
    from integrate_run10_references import source
    d=read(REPORT)
    for rel,h in d["input_receipts"].items():
        p=ROOT/rel
        if digest(p)!=h:raise ValueError("Evidence changed "+rel)
        ledger.input_paths.add(p)
    ledger.input_paths.add(REPORT)
    path=REPORT.relative_to(ROOT).as_posix()
    focal_receipt=read(OUT/(FOCAL+".json"))
    targets={r["work_id"]:r for r in d["focused_reviews"]}
    dims=("abstract","assessment","authors","affiliations_projects")
    tids={"T-"+dim+"-"+wid for wid in targets for dim in dims}
    for old in iter_logical("tasks.jsonl"):
        if old["task_id"] in tids:ledger.latest[old["task_id"]]=old
    works={w["work_id"]:w for w in iter_logical("works.jsonl") if w["work_id"] in targets}
    for r in d["items"]:
        tid=r["task_id"];wid=r["work_id"]
        if tid not in ledger.latest:raise ValueError("Historical reference task missing "+tid)
        current=ledger.adds["tasks"].get(tid,ledger.latest[tid])
        qids=[s["query_id"] for s in r["source_evidence"]]
        e=ledger.task(tid,wid,"references",r["next_action"],current["task_state"],qids)
        e["normalized_parameters"].update(cp14_alternative_list_review=path,cp14_prior_position=r["prior_position"])
    for wid,r in targets.items():
        old=works[wid]; current=ledger.changes["works"].get(wid,(old,old))[1]; work=deepcopy(current)
        if work["abstract_items"] or [a.get("display_name") for a in work["authors"]]!=r["prior_author_order"]:
            raise ValueError("Existing author or abstract state changed "+wid)
        rid="MR-R13-GAP-"+token(wid)
        ident="MED:"+r["pmid"];absdata=r["abstract"]
        for dim in dims:
            tid="T-"+dim+"-"+wid
            if tid not in ledger.latest:raise ValueError("Inherited task missing "+tid)
            state=work["dimension_status"][dim];qids=[FOCAL]
            if dim=="abstract" and not absdata:
                reason="返回的 MED 出版元数据不含摘要，保留其他摘要来源复查。"
            elif dim=="assessment" and not absdata:
                continue
            elif dim in ("abstract","assessment"):
                reason=absdata["boundary"]
                if state in ("pending","restricted","retryable_error"):state="partial"
            elif dim=="authors":
                if r["byline_decision"]=="cross_source_author_order_conflict":
                    reason="两份来源对同一 DOI 的作者先后排序互异，继续核对出版时署名。";qids=r["query_ids"]
                else:reason="与该版本 MED 署名逐位比对。作者个人作品与独立身份继续核验。"
            else:
                if not r["publication_affiliations"] and not r["deposited_awards"]:continue
                reason="保留 MED 出版记录中的署名机构字符串和资助编号。独立机构身份及正式项目关系继续核验。"
                if state in ("pending","restricted","retryable_error"):state="partial"
            e=ledger.task(tid,wid,dim,reason,state,qids)
            e["supporting_record_ids"].append(rid)
            e["normalized_parameters"].update(cp14_focal_review=path,publication_pmid=r["pmid"])
            work["dimension_status"][dim]=state
        if absdata:
            src=source(focal_receipt,ident,"Published abstract",absdata["boundary"])
            work["abstract_items"].append(dict(status="chinese_summary_from_abstract",text=absdata["summary_zh"],source=src,
                version_id=r["version_id"],license="Original Chinese summary; source abstract not reproduced.",summarizer="Codex 摘要复核",
                date=d["reviewed_at_utc"][:10],source_language="en",verification_status="source_supported"))
            work.update(abstract_status="chinese_summary_from_abstract",abstract_source=src)
        ledger.modify("works",old,work);ledger.works[wid]=work
        ledger.add("manual-reviews",dict(review_id=rid,run_id=RUN,review_type="published_abstract_and_byline_evidence" if absdata else "publication_byline_evidence",
            entity_id=wid,reviewer="Codex 书目与摘要复核",recorded_at_utc=d["reviewed_at_utc"],artifact=path,
            notes=(absdata["boundary"] if absdata else "可用记录未载摘要，保留原摘要缺口。")+" 署名复核结果为 "+r["byline_decision"]+"。"))
    return d["counts"]


if __name__=="__main__":prepare()
