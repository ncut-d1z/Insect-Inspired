"""Use the remaining untested DOI-to-PubMed routes for CP15 empty-list parents."""
from collections import defaultdict
from functools import partial
from run10_reference_records import doi, identifiers, norm, request_identities
from run11_reference_inventory import raw_ids
from run14_empty_lists import INVENTORY
from run14_recursive import CP, RUN, Canonical, query
from search_run11_bibliography import EPMC, OUT, ROOT, SCOPE, TEMP, digest, european, owners_input, read, stamp, write
from storage import iter_logical, matching_logical

REPORT=TEMP/"reports"/(RUN+"-gap-routes.json")


def main():
    inventory=read(INVENTORY)["items"]
    already=set();paths={INVENTORY}
    for p in [*OUT.glob("Q-RUN13-GAP-EP-DOI-*.json"),OUT/"Q-RUN14-GAP-NINE-MED-A1.json"]:
        q=read(p)
        if q["status"]=="success" and q.get("page_complete"):
            already.update(o["work_id"] for o in q["owners"]);paths.add(p)
    todo=[o for o in inventory if o["doi"] and not o["epmc"] and o["work_id"] not in already]
    works={w["work_id"]:w for w in matching_logical("works.jsonl",{"work_id":{o["work_id"] for o in todo}})}
    checks=[];needed={}
    for at in range(0,len(todo),25):
        group=todo[at:at+25]; bydoi={doi(o["doi"]):o for o in group}
        def project(reply):
            hits=reply["resultList"]["result"]
            if len(hits)!=int(reply["hitCount"]):
                raise ValueError("Incomplete alternative bibliography route")
            records=[]
            for h in hits:
                o=bydoi.get(doi(h.get("doi")))
                if not o:
                    continue
                w=works[o["work_id"]]
                match=(h["source"]=="MED" and norm(h["title"]) in {norm(t) for t in (w["canonical_title"],*w["title_variants"])}
                       and str(h["pubYear"])==str(w["year"]))
                records.append(dict(id=h["id"],doi=doi(h["doi"]),title=h["title"],pub_year=h["pubYear"],has_references=h.get("hasReferences"),
                                    matched_work_id=o["work_id"] if match else None))
            return dict(records=records,returned_count=len(hits),visible_total=len(hits),page_complete=True)
        q=query("GAP-ROUTE-MED-"+str(at+1),"europepmc",EPMC+"search",
                dict(query="SRC:MED AND ("+" OR ".join('DOI:"'+d+'"' for d in bydoi)+")",format="json",pageSize=100,resultType="lite"),
                owners_input(group),"Inspect previously untested DOI-to-PubMed routes, including journal reference-list availability.",project)
        paths.add(OUT/(q["query_id"]+".json"))
        for o in group:
            hits=[r for r in q.get("records",[]) if r["matched_work_id"]==o["work_id"]]
            case=dict(work_id=o["work_id"],work_key=o["work_key"],task_id=o["task_id"],catalogue_query=q["query_id"],list_query_ids=[],recovered_positions=0)
            if len(hits)==1:
                r,=hits
                case.update(matched_pmid=r["id"],index_indicator=r["has_references"])
                if r["has_references"]=="Y":
                    parent={**o,"epmc":"MED:"+r["id"]};orders=[];complete=False
                    for pg in european("GAP-ROUTE-LIST",parent,query):
                        paths.add(OUT/(pg["query_id"]+".json"));case["list_query_ids"].append(pg["query_id"])
                        if pg["status"]=="success":
                            orders.extend(int(x["citedOrder"]) for x in pg["records"])
                            for x in pg["records"]:
                                for k in raw_ids(x,"europepmc"):
                                    needed.setdefault(k,owners_input([o])[0])
                            complete=pg["page_complete"]
                    if not complete or orders!=list(range(1,pg["visible_total"]+1)):
                        raise ValueError("Inspect partial or ambiguous reference positions for "+o["work_key"])
                    case.update(recovered_parent=parent["epmc"],recovered_positions=len(orders))
            checks.append(case)
    existing=set()
    if needed:
        for dataset in ("works","versions","aliases"):
            for record in iter_logical(dataset+".jsonl"):
                if record.get("verification_status") not in ("conflicting","rejected"):
                    existing.update(identifiers(record)&needed.keys())
        for prefix in Canonical.metadata_prefixes:
            for p in Canonical.metadata_files(prefix):
                q=read(p)
                if q["status"]=="success":
                    for r in q.get("records",[]):
                        existing.update(k for k in (r.get("doi"),r.get("epmc"),r.get("openalex")) if k in needed)
        blocks=defaultdict(list)
        for k in sorted(needed.keys()-existing):
            blocks["europepmc" if k.startswith(("MED:","PPR:")) else "crossref"].append(k)
        for source,ids in blocks.items():
            for pos in range(0,len(ids),70):
                packet=ids[pos:pos+70];owners={needed[k]["task_id"]:needed[k] for k in packet}
                q=request_identities(packet,source,list(owners.values()),partial(query,cohort="GAP-ROUTE"))
                paths.add(OUT/(q["query_id"]+".json"))
    counts=dict(parents=len(checks),matched=sum(bool(r.get("matched_pmid")) for r in checks),
                recovered_parents=sum(bool(r["recovered_positions"]) for r in checks),recovered_positions=sum(r["recovered_positions"] for r in checks),
                candidate_identifiers=len(needed),cached_identifiers=len(existing))
    write(REPORT,dict(run_id=RUN,scope_id=SCOPE,checkpoint_id=CP,checked_at_utc=stamp(),counts=counts,items=checks,
                      input_receipts={p.relative_to(ROOT).as_posix():digest(p) for p in paths}))
    print(counts,flush=True)


if __name__=="__main__":
    main()
