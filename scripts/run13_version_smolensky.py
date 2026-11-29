"""Search the named journal for Smolensky's cited in-press article."""
from run13_version_extra_sources import cohort
from run13_version_screen import CP, RUN
from search_run11_bibliography import CR, ROOT, request


def fetch():
    if (ROOT / ".git/RUN-0013-sync-halt").exists():
        raise RuntimeError("Native Git recovery pending")
    task, = [t for t in cohort() if t["task_id"].endswith("b3397d79")]
    params = {"query.bibliographic":"Smolensky On the proper treatment of connectionism Behavioral and Brain Sciences",
              "filter":"type:journal-article,from-pub-date:1986-01-01,until-pub-date:1990-12-31,issn:0140-525X", "rows":6}

    def project(data):
        msg = data["message"]
        fields = ("DOI","title","container-title","published","published-online","published-print","volume","issue","page","author")
        rows = [{k:r[k] for k in fields if k in r} for r in msg["items"]]
        for r in rows:
            r["author"] = [{k:a[k] for k in ("given","family","name") if k in a} for a in r.get("author",())]
        return dict(records=rows, returned_count=len(rows), visible_total=int(msg["total-results"]),
                    page_complete=len(rows)==int(msg["total-results"]), candidate_window=len(rows))

    q = request("P4-ADD-SMOLENSKY", "crossref", CR, params, [dict(task_id=task["task_id"],work_id=task["citing_work_id"])],
                "Compare the printed journal article with the indexed 1990 book chapter using the named author's journal and title.",
                project, run_id=RUN,checkpoint=CP)
    print(q["query_id"], q["status"], [(r["DOI"],r["title"],r.get("page")) for r in q.get("records",[])], flush=True)


if __name__ == "__main__":
    fetch()
