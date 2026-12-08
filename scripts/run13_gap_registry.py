"""Compare DOI aliases and a deposited byline with authoritative bibliographic registrations."""
from run13_gap_search import INVENTORY, ask
from search_run11_bibliography import CR, EPMC, OUT, ROOT, owners_input, read
from run10_reference_records import doi


def main():
    parents=read(INVENTORY)["items"]
    requested={"10.1126/science.897687","10.1126/science.198.4312.75","10.1093/geronj/44.4.m118","10.1093/geronj/44.5.m118","10.1163/15685680260174065"}
    group=[p for p in parents if p["doi"] in requested]
    if len(group)!=3:raise ValueError("The targeted parents differ")
    def registry(data):
        msg=data["message"];hits=msg["items"]
        if len(hits)!=msg["total-results"] or len({doi(r["DOI"]) for r in hits})!=len(hits):raise ValueError("Incomplete DOI registrations")
        fields=("DOI","title","author","published","volume","issue","page","container-title","type","reference-count","reference","relation","alternative-id")
        records=[{k:r[k] for k in fields if k in r} for r in hits]
        return dict(records=records,visible_total=len(hits),returned_count=len(hits),page_complete=True,missing_identifiers=sorted(requested-{doi(r["DOI"]) for r in hits}))
    def med(data):
        hits=data["resultList"]["result"]
        if len(hits)!=int(data["hitCount"]):raise ValueError("Incomplete duplicate-identity lookup")
        fields=("id","source","doi","title","authorString","journalTitle","pubYear","journalVolume","issue","pageInfo","hasReferences","pubType")
        records=[{k:r[k] for k in fields if k in r} for r in hits]
        return dict(records=records,visible_total=len(hits),returned_count=len(hits),page_complete=True)
    if (ROOT/".git/RUN-0013-sync-halt").exists():raise RuntimeError("Synchronization is halted")
    for label,provider,url,args,project in (("DOI","crossref",CR,dict(filter=",".join("doi:"+k for k in sorted(requested)),rows=len(requested)),registry),
            ("MED","europepmc",EPMC+"search",dict(query='SRC:MED AND ('+" OR ".join('DOI:"'+k+'"' for k in sorted(requested))+')',format="json",resultType="lite",pageSize=25),med)):
        if (ROOT/".git/RUN-0013-sync-halt").exists():raise RuntimeError("Synchronization is halted")
        q=ask("GAP-REGISTER-"+label,provider,url,args,owners_input(group),"Check journal, date, pages, author order and version identity for discrepant bibliographic records.",project)
        print(q["query_id"],q["status"],q.get("returned_count"),flush=True)


if __name__=="__main__":main()
