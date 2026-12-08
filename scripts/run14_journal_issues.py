"""Identify cited journal issues that predate the target's later online catalogue date."""
from collections import defaultdict
from functools import lru_cache
import hashlib
import json
import re

from checkpoint_cp10 import require
from integrate_run10_references import source
from run10_reference_records import doi, norm, token
from run13_version_reviews import date_field
from run14_version_positions import EVENTS, REPORT as POSITIONS
from run14_version_review import REPORT as DATES
from search_run11_bibliography import OUT, ROOT, SCOPE, TEMP, digest, read, stamp, write
from storage import iter_logical, matching_logical

RUN = "RUN-0014"
CP = "CP-0016"
REPORT = TEMP / "reports/RUN-0014-cited-journal-issues.json"


def journal_key(value):
    return norm(re.sub(r"\s*\(Basel\)\s*$", "", value or "", flags=re.I))


def prepare():
    inputs = {DATES, POSITIONS, EVENTS}
    @lru_cache(maxsize=32)
    def receipt(qid):
        path = OUT / (qid + ".json")
        inputs.add(path)
        result = read(path)
        require(result["query_id"] == qid and result["status"] == "success", "Unusable receipt " + qid)
        return result
    positions = {r["task_id"]: r for r in read(POSITIONS)["items"]}
    events = read(EVENTS)["event_sequence_at_cp15"]
    items = []
    for case in read(DATES)["chronology_checks"]:
        obs = case["identity_and_date_observations"]
        def unique(role, field):
            found = [o for o in obs if o["role"] == role and o["title_matches"] and o[field]]
            return found[0] if len(found) == 1 else None
        citing = unique("citing", "published")
        online = unique("cited", "online_date")
        indexed = unique("cited", "first_publication_date")
        if not (citing and online and indexed and indexed["first_publication_date"][:4] < citing["published"][:4] < online["online_date"][:4]):
            continue
        tid = case["task_id"]
        medrows = [r for r in receipt(indexed["query_id"])["records"] if r.get("source") == "MED" and doi(r.get("doi")) == indexed["doi"]]
        online_rows = [r for r in receipt(online["query_id"])["records"] if doi(r.get("DOI")) == online["doi"]]
        require(len(medrows) == len(online_rows) == 1 and indexed["work_id"] == online["work_id"], "Ambiguous catalogue identity")
        med, web = medrows[0], online_rows[0]
        year = str(med.get("pubYear") or "")
        require(year == indexed["first_publication_date"][:4] and date_field(web, "published-online") == online["online_date"], "Catalogue chronology changed")
        receipt(citing["query_id"])
        for occ in positions[tid]["occurrence_evidence"]:
            bindings = [b for b in occ["source_bindings"] if b["publisher_position_sha256_matches"]]
            if len(bindings) != 1:
                continue
            qid = bindings[0]["query_id"]
            parents = [r for r in receipt(qid)["records"] if doi(r.get("DOI")) == citing["doi"]]
            if len(parents) != 1:
                continue
            p = parents[0]
            number = int(occ["section"].rsplit(", ", 1)[1])
            entry = p["reference"][number - 1]
            literal = entry.get("unstructured") or json.dumps(entry, ensure_ascii=False, separators=(",", ":"))
            require(0 < number <= len(p["reference"]) and hashlib.sha256(literal.encode()).hexdigest() == occ["reference_sha256"]
                    and date_field(p, "published") == citing["published"], "Deposited position or parent date differs")
            require(occ["citing_work_id"] == citing["work_id"] and occ["cited_work_id"] == indexed["work_id"], "Occurrence endpoint changed")
            title = norm(med.get("title"))
            first_author = med["authorString"].split(",")[0].split()[0].casefold()
            printed_authors = re.findall(r"[^\W_]+", (entry.get("author") or "").split(";")[0].casefold())
            enough = all(entry.get(k) for k in ("year", "volume", "first-page", "author", "journal-title"))
            checks = {"原串缺少卷页等著录字段":enough, "DOI 未匹配":doi(entry.get("DOI")) == indexed["doi"],
                      "题名未精确匹配":bool(title and
                          (title == norm(entry.get("article-title")) or title in norm(entry.get("unstructured")))),
                      "年份未匹配":str(entry.get("year")) == year, "卷未匹配":str(entry.get("volume")) == med.get("journalVolume"),
                      "首页未匹配":str(entry.get("first-page")) == (med.get("pageInfo") or "").split("-")[0],
                      "首位作者未匹配":first_author in printed_authors,
                      "刊名未匹配":journal_key(entry.get("journal-title")) == journal_key(med["journalTitle"])}
            gaps = [reason for reason, passed in checks.items() if not passed]
            items.append(dict(task_id=tid, prior_event=events[tid], citing_work_id=citing["work_id"], cited_work_id=indexed["work_id"],
                              occurrence_id=occ["occurrence_id"], position=number, reference_sha256=occ["reference_sha256"],
                              printed_query=qid, med_query=indexed["query_id"], citing_doi=citing["doi"], cited_doi=indexed["doi"],
                              citing_date=citing["published"], online_date=online["online_date"], pmid=med["id"], title=med["title"],
                              journal=med["journalTitle"], year=year, volume=med.get("journalVolume"), issue=med.get("issue"),
                              pages=med.get("pageInfo"), structured_citation=bool(enough), version_supported=not gaps, unverified_reasons=gaps,
                              evidence_queries=sorted({qid, citing["query_id"], online["query_id"], indexed["query_id"]})))
    require(len({i["task_id"] for i in items}) == len(items), "Review multiple positions for one ticket separately")
    reviewed = [i for i in items if i["structured_citation"]]
    supported = [i for i in items if i["version_supported"]]
    counts = dict(compared_positions=len(items), manual_reviews=len(reviewed), cited_publications_supported=len(supported),
                  with_indexed_issue_number=sum(bool(i["issue"]) for i in supported), distinct_publications=len({i["pmid"] for i in supported}))
    write(REPORT, dict(run_id=RUN, checkpoint_id=CP, scope_id=SCOPE, reviewed_at_utc=stamp(), counts=counts, items=items,
                       input_receipts={p.relative_to(ROOT).as_posix():digest(p) for p in sorted(inputs)}))
    print(counts, flush=True)


def register(ledger):
    report = read(REPORT)
    rows = [i for i in report["items"] if i["structured_citation"]]
    tasks = {i["task_id"]:i for i in rows}
    baseline = {}
    for event in matching_logical("tasks.jsonl", {"task_id":set(tasks)}):
        tid = event["task_id"]
        seq = tasks[tid]["prior_event"]
        if event["event_sequence"] == seq:
            baseline[tid] = event
        if event["event_sequence"] > seq:
            previous = ledger.latest[tid]
            stable = ("entity_id","task_type","task_state","cursor","normalized_parameters","unknown_since_utc",
                      "deadline_at_utc","failure_reason","review_condition","dependency_ids")
            require(event["checkpoint_id"] == CP and event["event_sequence"] == previous["event_sequence"] + 1 and
                    all(event.get(k) == previous.get(k) for k in stable) and set(previous["query_ids"]) <= set(event["query_ids"])
                    and event["attempt_count"] >= previous["attempt_count"], "Inspect intervening task decision " + tid)
        ledger.latest[tid] = event
    target_ids = {i["cited_work_id"] for i in rows}
    versions = defaultdict(list)
    for v in iter_logical("versions.jsonl"):
        if v["work_id"] in target_ids:
            versions[v["work_id"]].append(v)
    for i in rows:
        tid = i["task_id"]
        old = ledger.latest[tid]
        require(tid in baseline and old["task_state"] == "needs_disambiguation", "Original version ticket changed " + tid)
        wid = i["cited_work_id"]
        issue = f"({i['issue']})" if i["issue"] else ""
        label = f"{i['journal']} {i['year']}, {i['volume']}{issue}, {i['pages']}"
        note = f"施引书目第 {i['position']} 项与 MED:{i['pmid']} 对照。"
        binding = None
        if i["version_supported"]:
            note += f"题名、首位作者、刊名、年份、卷及首页相符，所引期刊发表记录为 {label}。目录的上线日期为 {i['online_date']}。"
            if not i["issue"]:
                note += "目录未给出期号，期号保留待核实。"
            matches = [v for v in versions[wid] if v["version_type"] == "version_of_record" and
                       (v.get("version_date") or "")[:4] == i["year"] and v.get("identifiers",{}).get("pmid") == i["pmid"]]
            require(len(matches) <= 1, "Ambiguous journal issue binding")
            if matches:
                binding = matches[0]["version_id"]
            else:
                binding = "V-R14-" + token(wid, "journal-issue", i["pmid"], i["year"], i["volume"], i["pages"])
                citation = source(read(OUT/(i["med_query"]+".json")), "MED:"+i["pmid"], "MED journal issue and pagination", label)
                record = dict(version_id=binding, work_id=wid, version_type="version_of_record", version_date=i["year"],
                              identifiers={"pmid":i["pmid"], "doi":i["cited_doi"]}, source=citation, url=citation["url"],
                              file_records=[], verification_status="source_supported", related_version_ids=[v["version_id"] for v in versions[wid]],
                              version_materialization="bibliographic_only", field_states={}, notes=label)
                versions[wid].append(ledger.add("versions",record))
        else:
            note += f"目录给出 {label}。{'、'.join(i['unverified_reasons'])}，所引期次仍待核实。"
        rid = "MR-R14-ISSUE-" + token(tid)
        ledger.add("manual-reviews", dict(review_id=rid, run_id=RUN, review_type="original_cited_version_bibliography",
                   entity_id=i["citing_work_id"], reviewer="Codex 书目复核", recorded_at_utc=report["reviewed_at_utc"],
                   artifact=REPORT.relative_to(ROOT).as_posix(), notes=note))
        event = ledger.task(tid,i["citing_work_id"],old["task_type"],note,"verified_complete" if binding else "needs_disambiguation",
                            i["evidence_queries"],source_id=old["source_id"])
        event["cursor"] = None if binding else old.get("cursor") or "original_citing_version_bibliography"
        event["normalized_parameters"].update(reviewed_target_work_id=wid,cited_manifestation=binding,deposit_position=i["position"],
                                              printed_and_indexed_work_records_differ=False,review_disposition="cited_journal_publication_supported" if binding else "journal_publication_unverified")
        event["supporting_record_ids"] = list(dict.fromkeys([*old["supporting_record_ids"],*event["supporting_record_ids"],i["occurrence_id"],rid,*([binding] if binding else [])]))
        require(all(event.get(k)==old.get(k) for k in ("unknown_since_utc","deadline_at_utc")), "Original deadline changed")
    return report["counts"]


if __name__ == "__main__":
    prepare()
