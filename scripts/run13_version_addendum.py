"""Compare 22 additional CP14 editorial-stage positions, preserving historical source identities."""
from collections import Counter
import json

from run10_reference_records import doi, norm
from run13_version_extra_sources import POSITIONS, cohort
from run13_version_reviews import REPORT as FIRST_REPORT
from run13_version_reviews import ReviewLedger, date_field, item, locate
from run13_version_screen import CP, RUN, SCREEN
from search_run11_bibliography import OUT, ROOT, SCOPE, TEMP, digest, read, stamp, write

REPORT = TEMP / "reports/RUN-0013-version-addendum.json"
ready_for_canonical = True
NOTES = {
    "da72c86e":"待刊题名使用 slowly and rapidly adapting，登载题名使用 SAI and RA，并保留扫描图案属性的副题。三位作者、期刊可交叉定位，书目未提供稿件版次。",
    "b39d71fb":"待刊条目注明 Foley、Primary distance perception、书名与三位编者。正规书章登记为 1978 年，181–213 页，书目没有稿本版号。",
    "a879dd41":"题名、作者与 PNAS 相符。期刊登记卷 106，19557–19562 页，待刊引文没有此前稿件的修订标识。",
    "9b7224e7":"结构化书目将 in press 填入卷号。Oruç 的登记论文有卷页和 PMID，题名一致，仍缺待刊稿历史。",
    "493c7c87":"Laughlin 的书目列出 Sarpeshkar 和 Neural Computation 待刊。登记题名相符，期刊页为 1601–1638，未给稿本版本。",
    "8b9f9431":"条目给出章节题名、作者与编者，书名写作 Processing Structures for Perception and Action。登记书章同题，容器名为 From Neuron to Action。保留书名关系与待刊稿版次疑义。",
    "d3f700b5":"蚊虫脑区文章的待刊条目列出四位作者与题名，登记作品可对应，期刊页为 207–240，无法定位稿本版次。",
    "61ed4d38":"施引条目直接印出 DOI 和待刊状态。系列序号印成 (***)，登记为 LXX；可定位出版文章，未得当时稿件的版次。",
    "b3397d79":"Pinker 第 92 条明示 Smolensky、connectionism 题名及 Behavioral and Brain Sciences。书目给的是期刊，Crossref 断言的旧目标是 1990 年书章。期刊登记为 1988 年第 11 卷第 1 期，1–23 页，DOI 10.1017/S0140525X00052432。现有书章引文边仅由第 92 条支持，记入端点冲突工单。待刊稿修订号继续待核。",
    "90902957":"Van Essen 的书章列出 The Visual Neurosciences、MIT 和两位编者。登记书章有页码 507–521，尚无待刊稿的独有标识。",
    "f99986ec":"条目将 Belknap 与 McCrea 的资料标为撰写中。登记题名、作者可对应 1988 年期刊文章，未确认撰写中稿本。",
    "05910f65":"条目列出 Hasan 等人的题名、PLoS Biology 和第 2 卷，登记得到文章号 e163。书目未给独立的待刊稿版本。",
    "5fc58086":"待刊条目标注 Charlton 与 Cardé 的 1990b 研究。期刊登记给出 1995–2004 页，Europe PMC 所收 AGR 记录同年同页，字母 b 未给出稿件修订信息。",
    "cb8536d4":"Cantera 和 Nässel 的待刊引文题名、期刊可和登记书目对应。期刊卷页可定位发表作品，尚无待刊版标识。",
    "15f25845":"条目题名以 Different expression patterns 开头，登记题名以 Expression patterns 开头并把物种写全。作者、期刊和其余题名相符，尚无版本序列证据。",
    "ce4822d3":"待刊状态写在结构化书目的卷号字段。Anand 的 fruitless 研究有实际页码 1569–1595，可定位正式文章，版次仍待核。",
    "f3974394":"书目列 Angelini、Kaufman、Annual Review of Genetics 和第 39 卷，登记文章为 95–119 页；待刊稿修订没有来源标识。",
    "d169f86a":"书目把 Nature 短文列为待刊，标 1985b。题名对应 527–530 页的登记论文，年份字母没有定位修订的证据。",
    "7b743321":"条目将 Hall 的果蝇求偶研究标为 1978b 撰写中，题名含 detailed dissection。正式记录为 1979 年并省去 detailed，仍缺撰写中稿本版次。",
    "6e702f6f":"待刊题名写 eve-devo，登记题名写 evo-devo。Crossref 在线日期为 2015-11-23，印刷日期为 2016-06，PubMed 卷期年为 2016。三个日期定位不同出版环节，原稿未编号。",
    "e1859ccc":"条目列 Orban 等人、Cheapmonkey 题名与 NATO ARW 会议。登记是 1990 年 Neurocomputing 章节，395–404 页，待刊稿仍缺修订依据。",
    "b1d417fa":"所印题名、两位作者和期刊对应 Ungerleider、Desimone 正式论文，登记为 147–163 页。未列此前待刊稿版本。",
}
SYMBOL = "b3397d79"
JOURNAL = "10.1017/s0140525x00052432"


def input_queries():
    return set(OUT.glob("Q-RUN13-P4-ADD-*.json"))


def raw_prefix(prefix):
    p, = [p for p in input_queries() if p.name.startswith("Q-RUN13-P4-ADD-"+prefix+"-A") and read(p)["status"] == "success"]
    return read(p)


def frozen_record(filename, key, value, inputs):
    path = TEMP / "partitions" / filename
    inputs.add(path)
    with path.open(encoding="utf-8") as stream:
        row, = [r for r in map(json.loads, stream) if r[key] == value]
    return row


def prepare():
    if REPORT.exists():
        raise ValueError("The addendum has been prepared")
    inputs = input_queries() | {SCREEN, FIRST_REPORT}
    primary_ids = {r["task_id"] for r in read(FIRST_REPORT)["items"]}
    cr, epmc, journal = (raw_prefix(p) for p in ("CROSSREF", "EUROPEPMC", "SMOLENSKY"))
    if set(NOTES) != set(POSITIONS):
        raise ValueError("Recheck additional manual cohort")
    complete_targets = {doi(r["DOI"]):r for r in cr["records"]}
    items = []
    for t in cohort():
        tid = t["task_id"]
        suffix = tid[-8:]
        if tid in primary_ids:
            raise ValueError("Repeated previously reviewed task")
        occ, = [o for o in t["occurrences"] if o["source_id"] == "crossref" and o["editorial_stage"]]
        ref, _, loc = locate(t, occ, inputs)
        if loc["position"] != POSITIONS[suffix]:
            raise ValueError("Printed position changed " + tid)
        registered = complete_targets[doi(t["cited_doi"])]
        indexed = [r for r in epmc["records"] if doi(r.get("doi")) == doi(t["cited_doi"])]
        queries = {loc["query_id"], cr["query_id"], epmc["query_id"]}
        conflict = None
        status = "editorial_stage_unresolved"
        if suffix == SYMBOL:
            queries.add(journal["query_id"])
            official, = [r for r in journal["records"] if doi(r["DOI"]) == JOURNAL]
            if (registered["type"] != "book-chapter" or date_field(registered,"published-print") != "1990"
                    or "Behavioral and Brain Sciences" not in ref["unstructured"]
                    or official["container-title"] != ["Behavioral and Brain Sciences"] or official["author"][0]["family"] != "Smolensky"
                    or date_field(official,"published-print") != "1988-03" or official["page"] != "1-23"
                    or "propertreatmentofconnectionism" not in norm(official["title"][0])
                    or "propertreatmentofconnectionism" not in norm(ref["unstructured"])):
                raise ValueError("Publisher records no longer support the journal/book distinction")
            edge = frozen_record("citation-edges/e70ea19934e62c1708c8509b9c87ee95820789d92999fd3718533a26f82acd9f.jsonl",
                                 "edge_id", "CE-R12-1260d2da2e43c3d0cdcf", inputs)
            historical = frozen_record("reference-occurrences/7252692f40ccbae7f4f8f42b851b3dcb6fc8b6b9edc7aeb884858143599fffcc.jsonl",
                                       "occurrence_id", loc["occurrence_id"], inputs)
            actual = frozen_record("works/3930214986fec03f2a32d06e22fa068df95ce9b5a5a92692becf4d262934394b.jsonl",
                                   "work_id", "W-R12-f68e109cf8c5412db6fa", inputs)
            if (edge["occurrence_ids"] != [loc["occurrence_id"]] or historical["cited_work_id"] != t["cited_work_id"]
                    or historical["verification_status"] != "source_supported" or doi(actual["doi"]) != JOURNAL):
                raise ValueError("CP14 historical support changed")
            conflict = dict(task_id="T-R13-IDENT-SMOLENSKY-92",historical_edge_id=edge["edge_id"], historical_occurrence_id=loc["occurrence_id"],
                            indexed_work_id=t["cited_work_id"], indexed_doi=t["cited_doi"], printed_match_work_id=actual["work_id"],
                            printed_match_doi=JOURNAL, surviving_old_edge_positions=[], matched_registry_record=official)
            status = "journal_book_endpoint_conflict"
        items.append(item(t, [loc], queries, status, NOTES[suffix], exact_original_version=None,
            registry_title=registered["title"], registry_container=registered.get("container-title",[]), registry_type=registered["type"],
            registry_page=registered.get("page"), registration_dates={k:date_field(registered,k) for k in ("published-print","published-online")},
            matching_europepmc_metadata=indexed, endpoint_conflict=conflict))
    for i, r in enumerate(items, 1):
        r["ordinal"] = i
    counts = dict(Counter(r["status"] for r in items))
    counts.update(reviewed_items=len(items), inherited_r11_reviewed=0, inherited_r12_reviewed=len(items),
                  original_version_supported=0, still_open=len(items), deposited_positions_reviewed=len(items),
                  later_citing_revision_only=0, additional_external_requests=len(input_queries()), reference_endpoint_conflict_tasks_added=1,
                  registry_targets_observed=len(complete_targets), europepmc_targets_observed=len({doi(r.get("doi")) for r in epmc["records"]}))
    write(REPORT, dict(run_id=RUN, scope_id=SCOPE, checkpoint_id=CP, reviewed_at_utc=stamp(), counts=counts, items=items,
                       input_receipts={p.relative_to(ROOT).as_posix():digest(p) for p in sorted(inputs)}))
    print(counts, flush=True)


class AddendumLedger(ReviewLedger):
    version_report = REPORT


def register(canonical):
    report = read(REPORT)
    for name, expected in report["input_receipts"].items():
        p = ROOT / name
        if digest(p) != expected:
            raise ValueError("Additional source changed " + name)
        if not name.startswith("temp/partitions/"):
            canonical.input_paths.add(p)
    canonical.input_paths.add(REPORT)
    ids = {r["task_id"] for r in report["items"]}
    ledger = AddendumLedger(ids, set())
    if ids != set(ledger.latest) or any(t["task_state"] == "verified_complete" for t in ledger.latest.values()):
        raise ValueError("Prior version state changed")
    ledger.cited(report)
    for r in report["items"]:
        event = ledger.adds["tasks"][r["task_id"]]
        old = ledger.latest[r["task_id"]]
        if any(event.get(k) != old.get(k) for k in ("deadline_at_utc","unknown_since_utc")):
            raise ValueError("Prior version clock changed")
        loc, = r["reference_positions"]
        event["normalized_parameters"]["version_review_reference_positions"] = [str(loc["position"])]
        event["supporting_record_ids"] = list(dict.fromkeys([*event["supporting_record_ids"],loc["occurrence_id"]]))
        conflict = r["endpoint_conflict"]
        if conflict:
            fix = ledger.task(conflict["task_id"],r["citing_work_id"],"reference_identity",r["interpretation"],"needs_disambiguation",
                              r["evidence_queries"],source_id="crossref")
            fix["normalized_parameters"] = {k:conflict[k] for k in ("historical_edge_id","historical_occurrence_id",
                "indexed_work_id","indexed_doi","printed_match_work_id","printed_match_doi")}
            fix["cursor"] = "reconcile_journal_book_occurrence_and_discovery_paths"
            fix["supporting_record_ids"].extend([loc["occurrence_id"],conflict["historical_edge_id"],conflict["printed_match_work_id"]])
            event["normalized_parameters"].update(endpoint_conflict_task=fix["task_id"], conflicting_occurrence_ids=[loc["occurrence_id"]])
    for dataset, rows in ledger.adds.items():
        for key, row in rows.items():
            if key in canonical.adds[dataset]:
                raise ValueError("Overlapping version addendum " + key)
            canonical.add(dataset, row)
    from run13_version_endpoints import register as register_endpoints
    return {**report["counts"], **register_endpoints(canonical)}


if __name__ == "__main__":
    prepare()
