"""Cross-check publication chronology for newly inherited CP15 tickets and the oldest four cases."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

from run10_reference_records import doi
from run14_recursive import query
from run14_version_positions import REPORT as SCREEN
from search_run11_bibliography import CR, EPMC, OUT, read
from storage import matching_logical


@lru_cache(maxsize=1)
def targets():
    tids = {}
    for t in read(SCREEN)["items"]:
        if t["task_id"].startswith(("T-R13-CITED-", "T-BIB-CITED-VERSION-")):
            tids[t["task_id"]] = t
    by_id = defaultdict(set)
    for tid, row in tids.items():
        for occurrence in row["occurrence_evidence"]:
            for wid in (occurrence["citing_work_id"], occurrence["cited_work_id"]):
                if wid:
                    by_id[wid].add((occurrence["citing_work_id"], tid))
    groups = defaultdict(set)
    for w in matching_logical("works.jsonl", {"work_id": by_id}):
        code = doi(w.get("doi"))
        if code:
            groups[code].update(by_id[w["work_id"]])
    return groups


def fetch(source):
    groups = targets()
    cached = set()
    for p in OUT.glob("Q-RUN13-*EDITORIAL-*.json"):
        q = read(p)
        if q["status"] != "success" or q["source_id"] != source or not q.get("page_complete"):
            continue
        for r in q.get("records", []):
            if source == "crossref" and ("published-print" in r or "published-online" in r):
                cached.add(doi(r.get("DOI")))
            elif source == "europepmc" and r.get("firstPublicationDate"):
                cached.add(doi(r.get("doi")))
    ids = sorted(set(groups) - cached)
    for at in range(0,len(ids),30):
        packet = ids[at:at+30]
        owners = [dict(work_id=wid, task_id=tid) for wid,tid in sorted(set().union(*(groups[d] for d in packet)))]
        if source == "crossref":
            fields = ("DOI","title","author","published","published-print","published-online","issued",
                      "volume","issue","page","type","container-title","relation")
            endpoint = CR
            params = dict(filter=",".join("doi:"+d for d in packet), rows=len(packet), select=",".join(fields))
            def project(data):
                obj = data["message"]
                hits = obj["items"]
                if len(hits)!=obj["total-results"] or not {doi(r["DOI"]) for r in hits} <= set(packet):
                    raise ValueError("Incomplete or unrelated publication registrations")
                results = [{k:r[k] for k in fields if k in r} for r in hits]
                return dict(records=results, visible_total=len(hits), returned_count=len(hits), page_complete=True,
                            missing_identifiers=sorted(set(packet)-{doi(r["DOI"]) for r in hits}))
        else:
            endpoint = EPMC + "search"
            params = dict(query="SRC:MED AND (" + " OR ".join('DOI:"'+d+'"' for d in packet) + ")",
                          pageSize=100, resultType="lite", format="json")
            def project(data):
                hits = data["resultList"]["result"]
                if len(hits)!=int(data["hitCount"]):
                    raise ValueError("Incomplete biomedical metadata")
                fields = ("id","source","doi","title","pubYear","journalTitle","journalVolume","issue",
                          "pageInfo","authorString","firstPublicationDate","pubType")
                results = [{k:r[k] for k in fields if k in r} for r in hits]
                return dict(records=results, visible_total=len(hits), returned_count=len(hits), page_complete=True,
                            missing_identifiers=sorted(set(packet)-{doi(r.get("doi")) for r in hits}))
        q = query("P4-DATES-"+source.upper()+"-"+str(at+1), source, endpoint, params, owners,
                  "Compare print, online or first-publication dates and bibliographic identity for unresolved cross-date citations.", project)
        print(q["query_id"],q["status"],q.get("returned_count"),flush=True)


if __name__ == "__main__":
    targets()
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(fetch, ("crossref","europepmc")))
