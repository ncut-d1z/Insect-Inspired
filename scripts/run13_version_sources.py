"""Look up missing publication histories for families printed in the registered CP14 reference lists."""
from collections import defaultdict
import argparse
from run10_reference_records import doi, token
from run13_version_screen import CP, RUN, SCREEN
from search_run11_bibliography import OUT, ROOT, TEMP, digest, read, request, write


def family_cases():
    d = read(SCREEN)
    cases = [*d["previously_unreviewed_family_cases"],*d["items"]]
    groups = defaultdict(list)
    for r in cases:
        for family in {fam for o in r["occurrences"] if o["source_id"]=="crossref" for fam in o["family_identifiers"]}:
            groups[family].append(r)
    return groups


def history_paths(family):
    endpoint = "https://api.biorxiv.org/details/biorxiv/" + family
    for pattern in ("Q-RUN10-VBIO-*.json", "Q-RUN11-VER-*.json", "Q-RUN13-P4-VERS-*.json"):
        for path in OUT.glob(pattern):
            q = read(path)
            if (q.get("endpoint_or_url") == endpoint and q.get("status") == "success"
                    and q.get("source_id") == "publisher" and q.get("page_complete") and q.get("records")):
                yield path


def fetch(offset, limit):
    if not (TEMP/"runs"/(RUN+".json")).is_file():
        raise ValueError("Missing run bootstrap")
    groups=family_cases()
    ranked=sorted(groups, key=lambda f:(-len(groups[f]), f))
    for family in ranked[offset:offset+limit]:
        if list(history_paths(family)):
            continue
        if len(list(OUT.glob("Q-RUN13-P4-VERS-*.json")))+4>35:
            break
        rows=groups[family]
        owner={r["task_id"]:dict(task_id=r["task_id"],work_id=r["citing_work_id"]) for r in rows}
        def project(data):
            public = []
            for row in data.get("collection",[]):
                if doi(row.get("doi")) != family:
                    raise ValueError("Unbound preprint family")
                public.append({k:row.get(k) for k in ("doi","title","authors","date","version","published","server")})
            messages=data.get("messages",[])
            declared = int((messages or [{}])[0].get("total", len(public)))
            if declared != len(public):
                raise ValueError("Incomplete revision history")
            if public and (len({r["version"] for r in public})!=len(public)
                    or not all(r.get("title") and r.get("date") and str(r.get("version","")).isdigit() for r in public)):
                raise ValueError("Ambiguous revision metadata")
            return dict(records=public,returned_count=len(public),visible_total=len(public),page_complete=True,
                        service_messages=[{k:m[k] for k in ("status","count","total") if k in m} for m in messages])
        q=request("P4-VERS-"+token(family),"publisher","https://api.biorxiv.org/details/biorxiv/"+family,{},
            [owner[k] for k in sorted(owner)],"Reconcile the deposited cited preprint family with its dated bibliographic revision history.",
            project,run_id=RUN,checkpoint=CP)
        print(family,q["query_id"],q["status"],q.get("returned_count"),flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("offset",type=int)
    p.add_argument("limit",type=int)
    a=p.parse_args()
    fetch(a.offset,a.limit)
