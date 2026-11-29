"""Distinguish a cited preprint revision from a version marker present only in a later citing list."""
from collections import defaultdict
from functools import lru_cache
from hashlib import sha256
import json

from integrate_run11_reviews import Ledger
from run10_reference_records import doi, norm
from run13_version_reviews import date_field, register as register_cases
from run13_version_sources import history_paths
from run14_recursive import CP, RUN
from run14_version_positions import EVENTS, REPORT as SCREEN
from search_run11_bibliography import OUT, ROOT, SCOPE, TEMP, digest, read, stamp, write
from storage import matching_logical

REPORT = TEMP/"reports"/(RUN+"-version-reviews.json")


class ReviewLedger(Ledger):
    checkpoint = CP
    run_id = RUN
    id_prefix = "R14"
    version_report = REPORT


def prepare():
    rows = read(SCREEN)["items"]
    targets = [t for t in rows if t["screen"]=="printed_revision_candidate"]
    if len(targets)!=2:
        raise ValueError("Reconcile explicit revision candidates before adjudicating")
    inputs = {SCREEN,EVENTS}
    sequences=read(EVENTS)
    if (sequences["input_receipts"][SCREEN.relative_to(ROOT).as_posix()]!=digest(SCREEN) or
            set(sequences["event_sequence_at_cp15"])!={r["task_id"] for r in rows}):
        raise ValueError("Historical task-event binding differs")
    pool = set()
    for t in rows:
        for o in t["occurrence_evidence"]:
            pool.update(w for w in (o["citing_work_id"],o["cited_work_id"]) if w)
    works = {w["work_id"]:w for w in matching_logical("works.jsonl",{"work_id":pool})}
    @lru_cache(maxsize=32)
    def histories(family):
        prior = list(history_paths(family))
        recent = [p for p in OUT.glob("Q-RUN14-P4-FAMILY-*.json") if read(p)["endpoint_or_url"].endswith("/"+family) and read(p)["status"]=="success"]
        return prior+recent
    family_rows=[]
    for t in rows:
        details=[]
        for o in t["occurrence_evidence"]:
            for f in o["preprint_families"]:
                for p in histories(f):
                    inputs.add(p)
                    history=read(p)
                    revisions=[dict(revision=str(r["version"]),date=r["date"],title=r["title"],published_doi=r["published"]) for r in history["records"]]
                    details.append(dict(occurrence_id=o["occurrence_id"],printed_family=f,history_query=p.stem,revisions=revisions))
        if details:
            family_rows.append(dict(task_id=t["task_id"],families=details))
    items=[]
    for t in targets:
        loc, = [o for o in t["occurrence_evidence"] if o["explicit_revision_strings"]]
        bind, = [b for b in loc["source_bindings"] if b["publisher_position_sha256_matches"]]
        p=OUT/(bind["query_id"]+".json")
        inputs.add(p)
        a,b=(works[loc[k]] for k in ("citing_work_id","cited_work_id"))
        parent, = [r for r in read(p)["records"] if doi(r.get("DOI"))==doi(a["doi"])]
        position=int(loc["section"].split(", ")[-1]); entry=parent["reference"][position-1]
        lit=entry.get("unstructured") or json.dumps(entry,ensure_ascii=False,separators=(",",":"))
        if sha256(lit.encode()).hexdigest()!=loc["reference_sha256"]:
            raise ValueError("Changed original deposited position")
        queries={p.stem}; chosen=None
        if t["task_id"]=="T-R13-CITED-04033c340c836d3e7d0f":
            family="10.1101/540195"
            hp,=histories(family); history=read(hp); inputs.add(hp);queries.add(hp.stem)
            v,=[r for r in history["records"] if str(r["version"])=="1"]
            if (position!=50 or family+"v1" not in lit.lower() or norm(v["title"]) not in norm(lit)
                    or "rubin" not in lit.casefold() or not v["authors"].casefold().startswith("rubin")
                    or doi(v["published"])!=doi(b["doi"]) or doi(entry["DOI"])!=doi(b["doi"])
                    or v["date"]!="2019-02-05" or not v["date"]<date_field(parent,"published")==a["publication_date"]):
                raise ValueError("Preprint version, chronology or journal crosswalk changed")
            chosen=dict(provider="bioRxiv",doi=family,revision="1",date=v["date"],title=v["title"],query_id=hp.stem)
            status="original_version_supported"
            note="Chaudhuri 等（2019）书目第 50 条印有 Rubin 等的题名及 bioRxiv v1 链接。出版方记录确认 v1 于 2019-02-05 发布，并关联到该文的期刊 DOI。该引文早于 2019-10-18 期刊版，原列版本可定为 v1。"
        elif t["task_id"]=="T-R11-CITED-a13f8d3acb20aa011c45":
            if position!=132 or not entry["key"].endswith("v3.132") or doi(entry["DOI"])!="10.7554/elife.97769.1":
                raise ValueError("Later citing bibliography position changed")
            status="later_citing_revision_only"
            note="Cheong 等的施引预印本 v3 第 132 条明确标识 eLife 的 .1 版。已有条目定位于 v3，首发施引版本 v1 是否列有该文仍待核实。"
        else:
            raise ValueError("Unreviewed explicit revision case")
        items.append(dict(ordinal=len(items)+1,task_id=t["task_id"],citing_work_id=a["work_id"],cited_work_id=b["work_id"],
                          citing_doi=a["doi"],cited_registry_doi=b["doi"],deposit_position=position,
                          reference_positions=[dict(position=position,occurrence_id=loc["occurrence_id"],query_id=p.stem,reference_sha256=loc["reference_sha256"])],
                          evidence_queries=sorted(queries),exact_original_version=chosen,status=status,interpretation=note))
    observed=defaultdict(list)
    for p in [*OUT.glob("Q-RUN13-*EDITORIAL-*.json"),*OUT.glob("Q-RUN14-P4-DATES-*.json")]:
        q=read(p)
        if q["status"]!="success" or not q.get("page_complete"):
            continue
        for r in q.get("records",[]):
            ident=doi(r.get("DOI") or r.get("doi"))
            if not ident:
                continue
            observed[ident].append(dict(query_id=p.stem,source_id=q["source_id"],record=r))
    chronology=[]
    for t in rows:
        if not t["task_id"].startswith(("T-R13-CITED-","T-BIB-CITED-VERSION-")):
            continue
        pair=next(((o["citing_work_id"],o["cited_work_id"]) for o in t["occurrence_evidence"] if o["cited_work_id"]),None)
        entries=[]
        for role,wid in zip(("citing","cited"),pair or ()):
            work=works[wid]; d=doi(work["doi"]); titles={norm(x) for x in [work["canonical_title"],*work["title_variants"]] if x}
            for record in observed[d]:
                r=record["record"]; title=r.get("title") or ""; title=title[0] if isinstance(title,list) and title else title
                inputs.add(OUT/(record["query_id"]+".json"))
                entries.append(dict(role=role,work_id=wid,doi=d,query_id=record["query_id"],title_matches=norm(title) in titles,
                                    published=date_field(r,"published"),print_date=date_field(r,"published-print"),online_date=date_field(r,"published-online"),
                                    first_publication_date=r.get("firstPublicationDate"),volume=r.get("volume") or r.get("journalVolume"),pages=r.get("page") or r.get("pageInfo")))
        chronology.append(dict(task_id=t["task_id"],identity_and_date_observations=entries))
    counts=dict(inherited_tickets=len(rows),reviewed_items=len(items),original_version_supported=sum(bool(i["exact_original_version"]) for i in items),
                still_open_after_manual=sum(not i["exact_original_version"] for i in items),family_history_comparisons=len(family_rows),
                chronology_cases=len(chronology),chronology_with_matched_metadata=sum(any(e["title_matches"] for e in r["identity_and_date_observations"]) for r in chronology),
                manual_reviews=len(items))
    write(REPORT,dict(run_id=RUN,checkpoint_id=CP,scope_id=SCOPE,reviewed_at_utc=stamp(),counts=counts,items=items,
                      family_history_checks=family_rows,chronology_checks=chronology,
                      input_receipts={p.relative_to(ROOT).as_posix():digest(p) for p in sorted(inputs)}))
    print(counts,flush=True)


def register(ledger):
    return register_cases(ledger,report_path=REPORT,ledger_type=ReviewLedger)


if __name__=="__main__":
    prepare()
