"""Read publication bylines and indexed abstracts of admitted, unsummarized insect-vision papers."""
from run10_reference_records import doi, norm
from run11_source_limits import private_directory
from run14_recursive import RUN, frozen_rows, query
from search_run9_bibliography import facts
from search_run11_bibliography import EPMC, read, write

DOIS = ("10.1242/jeb.01818", "10.1242/jeb.043737", "10.1242/jeb.202.11.1491",
        "10.1242/jeb.202.11.1481", "10.1242/jeb.205.18.2785", "10.1152/jn.00950.2009",
        "10.1242/jeb.037945", "10.1371/journal.pone.0019486")


def fetch():
    works = {doi(w["doi"]): w for w in frozen_rows("works.jsonl") if doi(w["doi"]) in DOIS}
    if set(works) != set(DOIS) or any(w["abstract_items"] or not w["discovery_path"] for w in works.values()):
        raise ValueError("Recheck current abstract coverage and admission")
    owners = [dict(work_id=works[d]["work_id"], task_id="T-abstract-" + works[d]["work_id"]) for d in DOIS]
    cache = private_directory(RUN) / "focal-published-abstracts.json"
    def project(data):
        hits = data["resultList"]["result"]
        if int(data["hitCount"]) != len(hits):
            raise ValueError("Incomplete bibliographic page")
        records, texts, seen = [], {}, set()
        for hit in hits:
            d = doi(hit.get("doi"))
            w = works[d]
            if d in seen or hit["source"] != "MED" or norm(hit["title"]) not in {
                    norm(t) for t in (w["canonical_title"], *w["title_variants"])}:
                raise ValueError("Ambiguous publication identity: " + d)
            seen.add(d)
            item = facts(hit)
            item.update(work_id=w["work_id"], work_key=w["work_key"])
            item["grant_registrations"] = [{k: g[k] for k in ("grantId", "agency", "orderIn", "acronym") if k in g}
                                           for g in (hit.get("grantsList") or {}).get("grant", [])]
            records.append(item)
            if hit.get("abstractText"):
                texts[d] = hit["abstractText"]
        if cache.exists() and read(cache) != texts:
            raise ValueError("The approved abstract fields changed")
        if not cache.exists():
            write(cache, texts)
        return dict(records=records, visible_total=len(hits), returned_count=len(hits), page_complete=True,
                    missing_identifiers=sorted(set(DOIS) - seen))
    params = dict(query="SRC:MED AND (" + " OR ".join('DOI:"' + d + '"' for d in DOIS) + ")",
                  resultType="core", format="json", pageSize=20)
    q = query("FOCAL-INSECT", "europepmc", EPMC + "search", params, owners,
              "Check publication bylines, affiliations, grants and abstract-only results on insect motion and flight.", project)
    print(q["status"], q.get("returned_count"), q.get("error"), flush=True)


if __name__ == "__main__":
    fetch()
