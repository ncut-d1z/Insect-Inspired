"""Check alternate bibliographic abstract fields for the insect range review without an indexed MED abstract."""
from hashlib import sha256
from run10_reference_records import norm
from run11_source_limits import private_directory
from run13_gap_insect_source import FRONTIER
from run13_gap_search import RUN, ask
from search_run11_bibliography import CR, OA, OUT, ROOT, read, write

TITLE="How insects infer range from visual motion"


def main():
    owner,=[p for p in read(FRONTIER)["worklist"] if p["epmc"]=="MED:8420547"]
    focal_record,=[r for r in read(OUT/"Q-RUN13-INSECT-DIRECT-A1.json")["records"] if r["id"]=="8420547"]
    expected_year=int(focal_record["pubYear"])
    tasks=[dict(work_id=owner["work_id"],task_id="T-abstract-"+owner["work_id"])]
    for provider in ("openalex","crossref"):
        if (ROOT/".git/RUN-0013-sync-halt").exists():raise RuntimeError("Synchronization halted")
        if provider=="openalex":
            params={"filter":"pmid:8420547","select":"id,doi,ids,display_name,publication_year,authorships,biblio,abstract_inverted_index","per_page":10};url=OA
        else:
            params={"query.title":TITLE,"query.author":"Srinivasan","rows":4,"select":"DOI,title,author,published,page,abstract"};url=CR
        cache=private_directory(RUN)/("gap-insect-range-"+provider+".json")
        def project(reply):
            if provider=="openalex":hits=reply["results"];total=reply["meta"]["count"]
            else:hits=reply["message"]["items"];total=reply["message"]["total-results"]
            records=[];texts={}
            for r in hits:
                if provider=="openalex":
                    ident=r["id"].rsplit("/",1)[-1];title=r["display_name"];year=r["publication_year"]
                    names=[a["author"]["display_name"] for a in r["authorships"]];pmid=(r.get("ids") or {}).get("pmid","").rsplit("/",1)[-1]
                    tokens=sorted((n,word) for word,positions in (r.get("abstract_inverted_index") or {}).items() for n in positions)
                    if [n for n,_ in tokens]!=list(range(len(tokens))):raise ValueError("Noncontiguous abstract")
                    body=" ".join(word for _,word in tokens)
                else:
                    ident=r["DOI"];title=(r.get("title") or [""])[0];year=(r.get("published",{}).get("date-parts") or [[None]])[0][0]
                    names=[a.get("family") for a in r.get("author",[])];pmid=None;body=r.get("abstract") or ""
                match=norm(title)==norm(TITLE) and year==expected_year and any("srinivasan" in norm(a) for a in names)
                if provider=="openalex":match=match and pmid=="8420547"
                records.append(dict(source_identifier=ident,title=title,year=year,authors=names,pmid=pmid,parent_identity_supported=match,
                    abstract_sha256=sha256(body.encode()).hexdigest() if match and body else None))
                if match and body:texts[ident]=body
            if cache.exists() and texts!=read(cache):raise ValueError("Alternate abstract changed")
            if not cache.exists():write(cache,texts)
            return dict(records=records,returned_count=len(hits),visible_total=total,page_complete=(len(hits)==total),
                        selection="PMID" if provider=="openalex" else "first_four_ranked_title_author_candidates")
        q=ask("INSECT-DIRECT-RANGE-"+provider.upper(),provider,url,params,tasks,"Compare only bibliographic identifiers and abstract fields for a MED record that exposes no abstract.",project)
        print(q["query_id"],q["status"],q.get("returned_count"),flush=True)

if __name__=="__main__":main()
