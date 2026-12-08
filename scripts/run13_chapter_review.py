"""Register three individually reviewed chapter/book positions in the final CP15 frontier transaction."""
from datetime import datetime, timedelta

from run10_reference_records import doi, token
from search_run11_bibliography import ROOT, TEMP, digest, read

REPORT = TEMP / "reports/RUN-0013-Wiltschko-chapter-identity.json"
ready_for_canonical = True


def input_queries():
    # Both receipts belong to the same P3 source/identity transaction.
    return set()


def register(canonical):
    report = read(REPORT)
    for filename, checksum in report["input_receipts"].items():
        path = ROOT / filename
        if digest(path) != checksum:
            raise ValueError("Changed Wiltschko bibliography source " + filename)
        canonical.input_paths.add(path)
    canonical.input_paths.add(REPORT)
    pos_rows = {r["reference_position"]:r for r in report["results"]}
    if sorted(pos_rows) != [32, 33, 77]:
        raise ValueError("Unexpected reviewed positions")
    owner, = [w for w in canonical.works.values() if doi(w.get("doi")) == doi(pos_rows[32]["citing_doi"])]
    wid = owner["work_id"]
    possible = [*canonical.adds["reference-occurrences"].values(), *canonical.prior_positions.values()]
    references = {r["occurrence_id"]:r for r in possible if r["citing_work_id"] == wid}
    targets = {}
    reviews = []
    for pos, entry in pos_rows.items():
        occurrence, = [r for r in references.values()
                       if r["source"]["source_id"] == "crossref" and r["section"] == f"Deposited bibliography, {pos}"
                       and r["reference_label"] == entry["deposited_reference_key"]
                       and r["raw_fingerprint"] == entry["literal_reference_sha256"]]
        target_id = occurrence["cited_work_id"]
        if not target_id or doi(canonical.works[target_id].get("doi")) != doi(entry["asserted_doi"]):
            raise ValueError(f"Printed target and current canonical DOI differ at position {pos}")
        if occurrence["verification_status"] != "source_supported":
            raise ValueError(f"Current occurrence lacks support at position {pos}")
        if target_id in targets.values():
            raise ValueError("Two separate reviewed book and chapter positions collapsed")
        targets[pos] = target_id
        rid = "MR-R13-CHAPTER-" + token(wid, occurrence["occurrence_id"])
        note = (f"Wiltschko 书目第 {pos} 条，键 {entry['deposited_reference_key']}，位置 {occurrence['occurrence_id']}，"
                f"规范目标 {target_id}。Crossref 断言 DOI {entry['asserted_doi']}。{entry['interpretation']}")
        canonical.add("manual-reviews",dict(review_id=rid, run_id=report["run_id"], review_type="printed_chapter_or_book_identity",
                      entity_id=wid, reviewer="Codex 书目位置复核", recorded_at_utc=report["reviewed_at_utc"],
                      artifact=REPORT.relative_to(ROOT).as_posix(), notes=note))
        reviews.append(rid)
        if pos == 32:
            tid = "T-R13-PAGINATION-" + token(occurrence["occurrence_id"])
            if tid in canonical.latest or tid in canonical.adds["tasks"]:
                raise ValueError("Previously registered pagination conflict")
            note = "印出的书目为 243–256 页，章节登记为 243–254 页。起页已确认，末页需以独立书目信息复核。"
            task = canonical.task(tid, target_id, "bibliographic_pagination", note, "needs_disambiguation",
                                  entry["query_ids"], source_id="crossref")
            first = datetime.fromisoformat(report["reviewed_at_utc"])
            task.update(field_path="pages.end", unknown_since_utc=report["reviewed_at_utc"],
                        deadline_at_utc=(first + timedelta(hours=24)).isoformat().replace("+00:00", "Z"),
                        review_task_id=tid, cursor="compare_independent_bibliographic_end_page")
            task["normalized_parameters"] = dict(citing_work_id=wid, cited_work_id=target_id, occurrence_id=occurrence["occurrence_id"],
                registered_doi=entry["asserted_doi"], position=pos, reference_key=entry["deposited_reference_key"],
                printed_pages=entry["literal_pages"], registered_pages=entry["registered_pages"])
            task["supporting_record_ids"].extend([occurrence["occurrence_id"],rid,target_id])
    return dict(stage="P3", reviewed_items=len(reviews), source_positions_reviewed=len(reviews),
                chapter_targets=2, book_targets=1, pagination_conflict_tasks_added=1, version_ticket_decisions=0,
                additional_external_requests=0, reviewed_occurrence_targets={str(k):v for k,v in targets.items()})
