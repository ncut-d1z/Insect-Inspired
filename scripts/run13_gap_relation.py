"""Examine structured MED bibliographic corrections and the alternate PMID reference list."""
from run13_gap_search import INVENTORY, ask
from search_run11_bibliography import EPMC, ROOT, european, owners_input, read


def main():
    p,=[x for x in read(INVENTORY)["items"] if x["work_key"]=="Meltzoff1977"]
    if (ROOT/".git/RUN-0013-sync-halt").exists():raise RuntimeError("Synchronization halted")
    def metadata(data):
        rows=data["resultList"]["result"]
        if {r["id"] for r in rows}!={"897687","17741897"} or len(rows)!=2:raise ValueError("Unexpected MED record set")
        fields=("id","source","doi","title","authorString","pageInfo","firstPublicationDate","commentCorrectionList","pubTypeList","hasReferences")
        return dict(records=[{k:r[k] for k in fields if k in r} for r in rows],page_complete=True,visible_total=2,returned_count=2)
    q=ask("GAP-RELATION-MELTZOFF","europepmc",EPMC+"search",dict(query="SRC:MED AND (EXT_ID:897687 OR EXT_ID:17741897)",resultType="core",format="json",pageSize=10),
          owners_input([p]),"Check explicit corrections or duplicate-publication relations in the two same-issue MED metadata records.",metadata)
    print(q["query_id"],q["status"],flush=True)
    if (ROOT/".git/RUN-0013-sync-halt").exists():raise RuntimeError("Synchronization halted")
    for q in european("GAP-ALTERNATE-MELTZOFF",dict(**{k:v for k,v in p.items() if k!="epmc"},epmc="MED:17741897"),ask):
        print(q["query_id"],q["status"],q.get("returned_count"),flush=True)


if __name__=="__main__":main()
