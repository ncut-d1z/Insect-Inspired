"""Reinspect the 310 CP14 bibliographic gaps against retained receipts and different identifier routes."""
import argparse
from collections import Counter
from functools import partial
from hashlib import sha256

from run10_reference_records import doi
from run11_source_limits import private_directory
from search_run9_bibliography import facts
from search_run11_bibliography import EPMC, OUT, ROOT, TEMP, compatible_parent, digest, european, indexed, owners_input, read, request, stamp, write
from storage import iter_logical

RUN = "RUN-0013"
CP = "CP-0015"
OLD = TEMP / "reports/RUN-0012-reference-accounting.json"
FRONT = TEMP / "reports/RUN-0011-frontier-after-CP12.json"
INVENTORY = TEMP / "reports/RUN-0013-gap-inventory.json"
FOCAL = ("4568577","7252529","7264712","8836213","11911114","12116993","2754477","1342385")
ask = partial(request, run_id=RUN, checkpoint=CP)


def inventory():
    if INVENTORY.exists():
        return
    items = read(OLD)["no_visible_positions"]
    wanted = {r["work_id"] for r in items}
    if len(wanted) != len(items) or len(items) != 310:
        raise ValueError("CP14 gap ledger differs")
    originals = {r["work_id"]:r for r in read(FRONT)["worklist"] if r["work_id"] in wanted}
    works = {w["work_id"]:w for w in iter_logical("works.jsonl") if w["work_id"] in wanted}
    hashes = {p.relative_to(ROOT).as_posix():digest(p) for p in (OLD,FRONT)}
    coverage = {}
    for label in {r["source_batch"] for r in items}:
        path = ROOT / label
        batch = read(path)
        expected = read(OLD)["canonical_input_hashes"][label]
        if digest(path) != expected:
            raise ValueError("Earlier batch changed " + label)
        hashes[label] = expected
        for row in batch["worklist"]:
            if row["work_id"] not in wanted:
                continue
            if any(s["rows"] for s in row["sources"]) or (row.get("literal") or {}).get("rows"):
                raise ValueError("A nonempty parent entered the gap queue")
            qids = {s["query_id"] for s in row["sources"] if s.get("query_id")}
            for linked in (row.get("literal"), row.get("reference_index_indicator")):
                if linked and linked.get("query_id"):
                    qids.add(linked["query_id"])
            for qid in qids:
                path = OUT / (qid + ".json")
                rel = path.relative_to(ROOT).as_posix()
                if rel not in hashes:
                    hashes[rel] = digest(path)
                if hashes[rel] != batch["input_receipts"][rel]:
                    raise ValueError("CP14 raw receipt changed " + qid)
            coverage[row["work_id"]] = row
    result=[]
    for origin in items:
        wid=origin["work_id"]; w=works[wid]; owner=originals[wid]; prev=coverage[wid]
        if owner["work_key"] != w["work_key"] or prev["queue_position"] != origin["position"]:
            raise ValueError("Gap parent identity changed")
        tested=sorted({s["query_id"].split("IDX-",1)[1].split("-",1)[0].lower() for s in prev["sources"]
                       if s.get("query_id") and "IDX-" in s["query_id"]})
        result.append(dict(**origin, doi=owner["doi"], epmc=owner["epmc"], openalex=owner["openalex"],
             year=w.get("year"), first_author=(w["authors"] or [{}])[0].get("family_name"), title=w["canonical_title"], title_variants=w["title_variants"], has_canonical_abstract=bool(w["abstract_items"]),
             prior_sources=prev["sources"], prior_literal=prev.get("literal"), prior_indicator=prev.get("reference_index_indicator"),
             prior_deferred_sources=prev.get("deferred_sources",{}), prior_openalex_identifier_routes=tested))
    write(INVENTORY,dict(run_id=RUN,checkpoint_id=CP,recorded_at_utc=stamp(),parent_checkpoint="CP-0014",
           retained_empty_parents=len(result),input_receipts=hashes,items=result))
    print("Verified CP14 receipts",len(hashes),"empty parents",len(result),flush=True)


def oa():
    items=read(INVENTORY)["items"]
    for field in ("doi","epmc"):
        owners=[r for r in items if r[field] and field not in r["prior_openalex_identifier_routes"]]
        for at in range(0,len(owners),35):
            group=owners[at:at+35]
            q=indexed("GAP-OA-"+field.upper()+"-"+str(at+1),group,field,ask)
            print(q["query_id"],q["status"],q.get("returned_count"),flush=True)


def ep():
    items=read(INVENTORY)["items"]
    candidates=[r for r in items if r["doi"] and not r["epmc"]]
    for at in range(0,len(candidates),25):
        group=candidates[at:at+25]
        ids={doi(r["doi"]):r for r in group}
        query='SRC:MED AND ('+' OR '.join('DOI:"'+key+'"' for key in ids)+')'
        def project(reply):
            hits=reply["resultList"]["result"]
            if len(hits)!=int(reply["hitCount"]):raise ValueError("Incomplete PMID lookup")
            output=[]
            for h in hits:
                d=doi(h.get("doi"));w=ids.get(d)
                output.append(dict(id=h["id"],doi=d,title=h["title"],source=h["source"],
                    work_id=w["work_id"] if w and compatible_parent(h["title"],[w["title"],*w["title_variants"]]) else None,
                    has_references=h.get("hasReferences")))
            return dict(records=output,visible_total=len(hits),returned_count=len(hits),page_complete=True)
        q=ask("GAP-EP-DOI-"+str(at+1),"europepmc",EPMC+"search",dict(query=query,resultType="lite",format="json",pageSize=100),
              owners_input(group),"Search for MED reference-list identifiers of CP14 gap parents that lacked a saved PMID.",project)
        print(q["query_id"],q["status"],q.get("returned_count"),flush=True)
        if q["status"]!="success":continue
        counts=Counter(r["work_id"] for r in q["records"])
        for h in q["records"]:
            if h["source"]=="MED" and h["work_id"] and counts[h["work_id"]]==1 and h["has_references"]=="Y":
                owner={**ids[h["doi"]],"epmc":"MED:"+h["id"]}
                for listing in european("GAP-EP-RECOVER",owner,ask):
                    print(listing["query_id"],listing["status"],listing.get("returned_count"),flush=True)


def focal():
    group=[r for r in read(INVENTORY)["items"] if r["epmc"] and r["epmc"].split(":")[-1] in FOCAL and not r["has_canonical_abstract"]]
    byid={r["epmc"].split(":")[-1]:r for r in group}
    cache=private_directory(RUN)/"gap-focal-abstracts.json"
    def project(reply):
        raw=reply["resultList"]["result"]; out=[];texts={}
        if len(raw)!=int(reply["hitCount"]) or len(raw)!=len({h["id"] for h in raw}):raise ValueError("Incomplete focal batch")
        for h in raw:
            w=byid[h["id"]]
            if h["source"]!="MED" or not compatible_parent(h["title"],[w["title"],*w["title_variants"]]) or (w["doi"] and h.get("doi") and doi(w["doi"])!=doi(h["doi"])):
                raise ValueError("Focal PMID or title conflict")
            rec=facts(h);rec["work_id"]=w["work_id"];rec["work_key"]=w["work_key"]
            rec["grants"]=[{k:g[k] for k in ("grantId","agency","acronym","orderIn") if k in g} for g in (h.get("grantsList") or {}).get("grant",[])]
            out.append(rec)
            if h.get("abstractText"):texts[h["id"]]=h["abstractText"]
        if cache.exists() and read(cache)!=texts:raise ValueError("Focal abstract text changed")
        if not cache.exists():write(cache,texts)
        return dict(records=out,visible_total=len(out),returned_count=len(out),page_complete=True)
    q=ask("GAP-FOCAL","europepmc",EPMC+"search",dict(query="SRC:MED AND ("+" OR ".join("EXT_ID:"+k for k in byid)+")",resultType="core",format="json",pageSize=50),
          [dict(work_id=r["work_id"],task_id="T-abstract-"+r["work_id"]) for r in group],
          "Check only published abstracts, publication bylines and deposited grant metadata for motion studies in the CP14 gap cohort.",project)
    print(q["query_id"],q["status"],q.get("returned_count"),flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("inventory","oa","ep","focal"))
    args=parser.parse_args()
    {"inventory":inventory,"oa":oa,"ep":ep,"focal":focal}[args.action]()
