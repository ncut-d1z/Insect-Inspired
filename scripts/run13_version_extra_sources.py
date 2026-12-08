"""Batch DOI lookups for the additional unused CP14 editorial-stage positions."""
import argparse
from run10_reference_records import doi
from run13_version_editorials import CASES as FIRST
from run13_version_screen import CP, RUN, SCREEN
from search_run11_bibliography import CR, EPMC, ROOT, read, request

POSITIONS = {
    "b3397d79":92, "d3f700b5":164, "b39d71fb":7, "e1859ccc":11, "d169f86a":14,
    "b1d417fa":42, "f99986ec":7, "ce4822d3":3, "9b7224e7":19, "61ed4d38":19,
    "90902957":56, "05910f65":52, "493c7c87":7, "8b9f9431":20, "7b743321":15,
    "cb8536d4":6, "5fc58086":18, "15f25845":21, "f3974394":8, "6e702f6f":202,
    "da72c86e":1, "a879dd41":66,
}


def cohort():
    tasks = [r for r in read(SCREEN)["items"] if r["task_id"][-8:] in POSITIONS]
    if set(FIRST) & set(POSITIONS) or len(tasks) != len(POSITIONS) or any(r["screening"] != "editorial_stage" for r in tasks):
        raise ValueError("Changed additional review cohort")
    return tasks


def fetch(provider):
    if (ROOT / ".git/RUN-0013-sync-halt").exists():
        raise RuntimeError("Native Git recovery pending")
    tasks = cohort()
    ids = sorted({doi(r["cited_doi"]) for r in tasks})
    if not all(ids):
        raise ValueError("An indexed editorial node lacks its registered DOI")
    owners = [dict(task_id=r["task_id"], work_id=r["citing_work_id"]) for r in tasks]
    if provider == "crossref":
        endpoint = CR
        params = dict(filter=",".join("doi:" + i for i in ids), rows=len(ids))
        fields = ("DOI","title","container-title","volume","issue","page","author","published","published-online","published-print","subtitle","type","ISBN")
    else:
        endpoint = EPMC.rstrip("/") + "/search"
        params = dict(query=" OR ".join('DOI:"' + i + '"' for i in ids), resultType="lite", format="json", pageSize=100)
        fields = ("pmid","source","id","title","authorString","journalTitle","journalVolume","pageInfo","pubYear","doi","firstPublicationDate")

    def project(data):
        if provider == "crossref":
            rows = data["message"]["items"]
            hits = int(data["message"]["total-results"])
        else:
            rows = data["resultList"]["result"]
            hits = int(data["hitCount"])
        returned = {doi(r.get("DOI") or r.get("doi")) for r in rows}
        if len(rows) != hits or returned - set(ids):
            raise ValueError("Unbound or incomplete metadata result")
        projected = [{k:r[k] for k in fields if k in r} for r in rows]
        for r in projected:
            if "author" in r:
                r["author"] = [{k:a[k] for k in ("family","given","name") if k in a} for a in r["author"]]
        return dict(records=projected, returned_count=len(rows), visible_total=hits, missing=sorted(set(ids)-returned), page_complete=True)

    q = request("P4-ADD-" + provider.upper(), provider, endpoint, params, owners,
                "Compare unused CP14 deposited editorial-stage references with historical titles, pagination and publication dates.",
                project, run_id=RUN, checkpoint=CP)
    print(q["query_id"], q["status"], q.get("returned_count"), q.get("error"), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("provider", choices=("crossref","europepmc"))
    fetch(parser.parse_args().provider)
