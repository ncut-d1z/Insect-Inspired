"""Search an alternative bibliography for a parent whose only supplied index is unavailable."""
from collections import Counter
from pathlib import Path
import re
from run10_reference_records import doi, norm
from run11_source_limits import private_directory
from run12_reference_search import deferred
from search_run11_bibliography import CR, ROOT, OUT, digest, deposited, read, stamp
from storage import matching_logical


def alternate_search(owners, source_report, requester, run_id):
    report=read(source_report)
    unbound=[row for row in report["worklist"] if not row["sources"] and not row.get("literal") and
             not row.get("reference_index_indicator") and not row.get("alternative_catalogue")]
    if not unbound:
        return
    by_id={o["work_id"]:o for o in owners}
    ids={r["work_id"] for r in unbound}
    works={w["work_id"]:w for w in matching_logical("works.jsonl",{"work_id":ids})}
    for row in unbound:
        w=works[row["work_id"]];owner=by_id[w["work_id"]]
        if owner.get("doi") or not deferred("openalex",private_directory(run_id)):
            raise ValueError("Unexplained missing source " + w["work_key"])
        author=(w.get("authors") or [{}])[0]
        surname=author.get("family_name") or (author.get("display_name") or "").split(" ")[-1]
        year=str(w.get("year") or "")
        titles={norm(t) for t in (w["canonical_title"],*w["title_variants"]) if t}
        params={"query.bibliographic":w["canonical_title"]+" "+surname,"rows":50}
        if re.fullmatch(r"\d{4}",year):
            params["filter"]="from-pub-date:"+year+"-01-01,until-pub-date:"+year+"-12-31"
        def project(data):
            msg=data["message"];hits=msg["items"]
            selected=[{k:r[k] for k in ("DOI","title","author","published","type","container-title","volume","page","reference-count") if k in r}
                      for r in hits if any(norm(t) in titles for t in r.get("title",[]))]
            return dict(records=selected,returned_count=len(hits),visible_total=msg["total-results"],
                        page_complete=len(hits)==msg["total-results"],exact_title_candidates=len(selected))
        prefix="B"+str(report["starting_index"]+1).zfill(5)+"-TITLE-"+str(row["queue_position"])
        o=[dict(work_id=w["work_id"],task_id=row["task_id"])]
        q=requester(prefix,"crossref",CR,params,o,"Search by canonical title, publication year and first author when the inherited OpenAlex identifier is unavailable.",project)
        query_ids=[q["query_id"]]
        matches=[hit for hit in q.get("records",[]) if doi(hit.get("DOI")) and surname and
                 norm((hit.get("author") or [{}])[0].get("family"))==norm(surname) and
                 str(((hit.get("published") or {}).get("date-parts") or [[None]])[0][0])==year]
        row["alternative_catalogue"]=dict(query_id=q["query_id"],candidate_dois=[doi(hit.get("DOI")) for hit in matches],
            result_count=q.get("visible_total"),examined_results=q.get("returned_count"),status=q["status"],
            decision="no_confirmed_alternative_parent")
        if len(matches)==1 and q.get("page_complete"):
            identifier=doi(matches[0]["DOI"])
            prior=list(matching_logical("works.jsonl",{"work_id":{w["work_id"]}}))
            if len(prior)!=1 or prior[0].get("doi"):raise ValueError("Parent bibliographic identity changed")
            dep=deposited(prefix+"-DEP-01",[{**owner,"doi":identifier}],requester);query_ids.append(dep["query_id"])
            papers=[r for r in dep.get("records",[]) if doi(r.get("DOI"))==identifier and any(norm(t) in titles for t in r.get("title",[]))]
            if len(papers)==1:
                paper=papers[0];available="reference" in paper;n=len(paper.get("reference",[]))
                row["verified_bibliographic_identifiers"]={"doi":identifier}
                row["alternative_catalogue"]["decision"]="exact_title_year_author_and_deposit"
                row["sources"].append(dict(query_id=dep["query_id"],source_id="crossref",status=dep["status"],rows=n,
                    source_declared=paper.get("reference-count"),available=available,source_reconciled=available and n==paper.get("reference-count"),parent_title_conflict=False))
        for p in OUT.glob("Q-RUN"+str(int(run_id.split("-")[-1]))+"-"+prefix+"-*.json"):
            report["input_receipts"][p.relative_to(ROOT).as_posix()]=digest(p)
    positions=Counter()
    for row in report["worklist"]:
        for src in row["sources"]:positions[src["source_id"]]+=src["rows"]
        if row.get("literal"):positions["openalex"]+=row["literal"]["rows"]
    report["source_positions"]=dict(positions)
    report["sources_requested"]=len(report["input_receipts"])
    report["parents_with_rows"]=sum(bool(any(s["rows"] for s in row["sources"]) or (row.get("literal") or {}).get("rows")) for row in report["worklist"])
    report["alternative_catalogue_completed_at_utc"]=stamp()
    import json
    tmp=source_report.with_suffix(".tmp")
    tmp.write_text(json.dumps(report,ensure_ascii=False,separators=(",",":"))+"\n",encoding="utf-8")
    tmp.replace(source_report)
