"""Look for alternative catalog identities of the CP14 parents without DOI, and compare earlier cached records."""
from collections import defaultdict
import re

from run10_reference_records import doi, norm
from run13_gap_search import CP, INVENTORY, RUN, ask
from search_run11_bibliography import EPMC, OUT, ROOT, TEMP, digest, owners_input, read, stamp, write

CACHE = TEMP / "reports/RUN-0013-gap-cached-identities.json"


def titles():
    parents=[p for p in read(INVENTORY)["items"] if not p["doi"] or any(s["parent_title_conflict"] for s in p["prior_sources"])]
    for at in range(0,len(parents),10):
        group=parents[at:at+10]
        clauses=[]
        for p in group:
            t=p["title"].replace('"'," ").replace("\\"," ")
            clause='TITLE:"'+t+'"'
            if p["year"]:clause+=" AND PUB_YEAR:"+str(p["year"])
            clauses.append("("+clause+")")
        def project(reply):
            records=[]
            for item in reply["resultList"]["result"]:
                title=item.get("title") or ""
                candidates=[p["work_id"] for p in group if norm(title) in {norm(t) for t in [p["title"],*p["title_variants"]] if t}]
                records.append(dict(id=item["id"],source=item["source"],doi=doi(item.get("doi")),title=title,
                    pub_year=item.get("pubYear"),authors=item.get("authorString"),has_references=item.get("hasReferences"),
                    exact_title_candidates=candidates))
            total=int(reply["hitCount"])
            return dict(records=records,visible_total=total,returned_count=len(records),page_complete=len(records)==total,
                        next_page_cursor=reply.get("nextCursorMark") if len(records)<total else None)
        q=ask("GAP-TITLES-"+str(at+1),"europepmc",EPMC+"search",{"query":"SRC:MED AND ("+" OR ".join(clauses)+")",
                "format":"json","resultType":"lite","pageSize":100},owners_input(group),
                "Check alternate catalogue identities using parent titles and bibliographic publication years.",project)
        print(q["query_id"],q["status"],q.get("returned_count"),flush=True)


def cache():
    if CACHE.exists():return
    parents=read(INVENTORY)["items"]
    bytitle=defaultdict(set);byid=defaultdict(set);records={p["work_id"]:{} for p in parents}
    parent={p["work_id"]:p for p in parents}
    prior={p["work_id"]:{q["query_id"] for q in p["prior_sources"]} for p in parents}
    for p in parents:
        for title in [p["title"],*p["title_variants"]]:
            if title:bytitle[norm(title)].add(p["work_id"])
        for ident in [p.get("doi"),p.get("epmc"),p.get("openalex")]:
            if ident:byid[ident].add(p["work_id"])
    wanted_inputs={}
    for path in sorted(OUT.glob("Q-*.json")):
        if path.name.startswith("Q-RUN13-"):continue
        b=read(path)
        if b.get("status")!="success" or b.get("source_id") not in ("crossref","openalex","europepmc","publisher"):continue
        for row in b.get("records",[]):
            if not isinstance(row,dict):continue
            kind="reference" if isinstance(row.get("reference"),list) else "reference_ids" if isinstance(row.get("reference_ids"),list) else None
            t=row.get("parent_title") or row.get("title") or row.get("display_name")
            if isinstance(t,list):t=next((x for x in t if isinstance(x,str) and x),None)
            if not isinstance(t,str) or norm(t) not in bytitle:continue
            d=doi(row.get("DOI") or row.get("doi"))
            pid=row.get("pmid") or (row.get("id") if row.get("source")=="MED" else None)
            oid=str(row.get("source_identifier") or "").rsplit("/",1)[-1]
            identifiers={i for i in (d,("MED:"+str(pid) if pid else None),(oid if re.fullmatch(r"W\d+",oid) else None)) if i}
            for wid in bytitle[norm(t)]:
                if b["query_id"] in prior[wid]:continue
                overlap=sorted(i for i in identifiers if wid in byid[i])
                if not overlap and not identifiers:continue
                n=len(row[kind]) if kind else None
                key=(b["query_id"],d or "",str(pid or ""),oid)
                records[wid][key]=dict(query_id=b["query_id"],source_id=b["source_id"],matched_identifiers=overlap,
                    reported_identifiers=sorted(identifiers),exact_title=t,parent_list_field=kind,parent_list_positions=n,
                    identity_status="exact_title_and_identifier" if overlap else "candidate_title_only")
                if path not in wanted_inputs:wanted_inputs[path]=digest(path)
    items=[dict(work_id=p["work_id"],work_key=p["work_key"],prior_metadata=[*records[p["work_id"]].values()]) for p in parents]
    write(CACHE,dict(run_id=RUN,checkpoint_id=CP,recorded_at_utc=stamp(),
        input_receipts={INVENTORY.relative_to(ROOT).as_posix():digest(INVENTORY),**{p.relative_to(ROOT).as_posix():h for p,h in wanted_inputs.items()}},
        items=items,checked_parents=len(items),matching_historical_receipts=len(wanted_inputs),
        parents_with_matching_records=sum(bool(r["prior_metadata"]) for r in items)))
    print("Retained earlier evidence for",sum(bool(r["prior_metadata"]) for r in items),"parents",flush=True)


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("titles","cache"))
    args=parser.parse_args()
    {"titles":titles,"cache":cache}[args.action]()
