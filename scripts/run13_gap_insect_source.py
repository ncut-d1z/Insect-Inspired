"""Fetch only bibliography and published abstracts of selected insect vision parents from the CP14 frontier."""
import argparse

from run10_reference_records import doi
from run11_source_limits import private_directory
from run13_gap_search import RUN, ask
from search_run11_bibliography import EPMC, ROOT, TEMP, compatible_parent, read, write
from search_run9_bibliography import facts
from storage import iter_logical

FRONTIER = TEMP / "reports/RUN-0012-next-frontier.json"


def fetch(pmids):
    if (ROOT/".git/RUN-0013-sync-halt").exists():raise RuntimeError("Synchronization halted")
    owner={p["work_id"]:p for p in read(FRONTIER)["worklist"] if p.get("epmc") in {"MED:"+i for i in pmids}}
    if len(owner)!=len(pmids) or len(set(pmids))!=len(pmids) or not 1<=len(pmids)<=3:raise ValueError("Unexpected frontier parent identity")
    works={w["work_id"]:w for w in iter_logical("works.jsonl") if w["work_id"] in owner}
    if any(w["abstract_items"] or not w["discovery_path"] for w in works.values()):raise ValueError("Already studied or lacks admission path")
    bypmid={p["epmc"].split(":")[-1]:works[wid] for wid,p in owner.items()}
    cache=private_directory(RUN)/"gap-direct-insect-abstracts.json"
    def metadata(data):
        rows=data["resultList"]["result"]
        if {r["id"] for r in rows}!=set(pmids) or len(rows)!=len(pmids):raise ValueError("Changed MED parent set")
        recs=[];texts={}
        for r in rows:
            target=bypmid[r["id"]]
            if r["source"]!="MED" or (target.get("doi") and doi(r.get("doi"))!=doi(target["doi"])) or not compatible_parent(r["title"],[target["canonical_title"],*target["title_variants"]]):
                raise ValueError("Unresolved catalogue version "+r["id"])
            record=facts(r);record.update(work_id=target["work_id"],work_key=target["work_key"])
            if r.get("abstractText"):texts[r["id"]]=r["abstractText"]
            recs.append(record)
        if cache.exists() and read(cache)!=texts:raise ValueError("Changed published abstracts")
        if not cache.exists():write(cache,texts)
        return dict(records=recs,visible_total=len(rows),returned_count=len(rows),page_complete=True)
    q=ask("INSECT-DIRECT","europepmc",EPMC+"search",dict(query="SRC:MED AND ("+" OR ".join("EXT_ID:"+i for i in pmids)+")",resultType="core",format="json",pageSize=10),
          [dict(work_id=w["work_id"],task_id="T-abstract-"+w["work_id"]) for w in bypmid.values()],
          "Check publication metadata and abstracts of admitted CP14 insect vision parents without saved summaries.",metadata)
    print(q["query_id"],q["status"],q.get("returned_count"),flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pmids",nargs="+")
    fetch(parser.parse_args().pmids)
