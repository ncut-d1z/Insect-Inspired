"""Retrieve title, journal and pagination records for two deposited multi-part citations."""
from run13_version_screen import CP, RUN, SCREEN
from search_run11_bibliography import EPMC, ROOT, read, request

CASES = {"75dbf5b4", "c1b6d872", "129c8dae"}
SEARCH = ('(AUTH_FIRST:"Nowak" AND AUTH_LAST:"Bullier" AND TITLE:"cortical gray matter") OR '
          '(AUTH_FIRST:"Caviness" AND AUTH_LAST:"Frost" AND TITLE:"neocortex" AND PUB_YEAR:1980)')


def fetch():
    if (ROOT / ".git/RUN-0013-sync-halt").exists():
        raise RuntimeError("Native Git recovery pending")
    owners = [dict(task_id=t["task_id"],work_id=t["citing_work_id"]) for t in read(SCREEN)["items"] if t["task_id"][-8:] in CASES]
    def project(data):
        rows = data["resultList"]["result"]
        if len(rows) != int(data["hitCount"]):
            raise ValueError("Incomplete series lookup")
        fields = ("id","source","pmid","doi","title","authorString","journalTitle","pubYear","journalVolume","issue","pageInfo","firstPublicationDate")
        return dict(records=[{k:r[k] for k in fields if k in r} for r in rows], visible_total=len(rows), returned_count=len(rows), page_complete=True)
    q = request("P4-EDITORIAL-SERIES","europepmc",EPMC + "/search",
                dict(query=SEARCH,format="json",resultType="lite",pageSize=25),owners,
                "Locate separate series members using their printed authors, topics, year, title and pagination.",project,
                run_id=RUN,checkpoint=CP)
    print(q["query_id"], q["status"], q.get("error"), q.get("records"), flush=True)


if __name__ == "__main__":
    fetch()
