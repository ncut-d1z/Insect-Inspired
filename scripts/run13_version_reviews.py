"""Adjudicate deposited citation positions against official preprint histories and registry chronology."""
from collections import Counter
import hashlib
import json
import re

from integrate_run11_reviews import Ledger
from run10_reference_records import doi, norm
from run13_version_editorials import CASES as EDITORIALS
from run13_version_screen import CACHED, CP, DECISIONS, OLD, RUN, SCREEN
from run13_version_sources import family_cases, history_paths
from search_run11_bibliography import OUT, ROOT, SCOPE, TEMP, digest, read, stamp, write

REPORT = TEMP / "reports/RUN-0013-version-reviews.json"
PREPRINTS = {
    "e562af5d": (51, None, "later_citing_revision_only"),
    "18321ced": (91, None, "same_title_revisions"),
    "f0a04b70": (33, "1", "original_version_supported"),
    "3caa7f92": (57, None, "same_title_revisions"),
    "61a9f663": (143, None, "same_title_revisions"),
    "9e4e2bde": (86, None, "same_title_revisions"),
    "b6a69965": (62, None, "same_title_revisions"),
    "4c0ee75a": (83, "1", "original_version_supported"),
    "8368325f": (22, None, "family_without_title"),
    "0b86f0c6": (30, "1", "original_version_supported"),
    "313ee796": (67, None, "later_citing_revision_only"),
    "fbb9a531": (128, None, "later_citing_revision_only"),
    "bd6ce747": (87, None, "same_title_revisions"),
    "3438ff14": (66, "2", "original_version_supported"),
    "ae2298ee": (20, "1", "original_version_supported"),
}
SERIES_CASES = {"75dbf5b4", "c1b6d872", "129c8dae"}


def input_queries():
    return set(OUT.glob("Q-RUN13-P4-VERS-*.json")) | set(OUT.glob("Q-RUN13-P4-EDITORIAL-*.json"))


def date_field(record, field):
    parts = record.get(field, {}).get("date-parts", [[]])[0]
    return "-".join(f"{part:02d}" for part in parts) or None


def locate(task, occurrence, inputs):
    qid, = occurrence["source_queries"]
    path = OUT / (qid + ".json")
    inputs.add(path)
    listing = read(path)
    parent, = [r for r in listing["records"] if doi(r.get("DOI")) == doi(task["citing_doi"])]
    pos = int(occurrence["locator"].split(", ")[-1])
    ref = parent["reference"][pos - 1]
    literal = ref.get("unstructured") or json.dumps(ref, ensure_ascii=False, separators=(",", ":"))
    if listing["status"] != "success" or hashlib.sha256(literal.encode()).hexdigest() != occurrence["reference_sha256"]:
        raise ValueError("Deposited reference changed " + task["task_id"])
    loc = dict(position=pos, deposited_key=ref["key"], occurrence_id=occurrence["occurrence_id"],
               reference_sha256=occurrence["reference_sha256"], query_id=qid)
    return ref, parent, loc


def item(task, locs, queries, status, note, **details):
    return dict(task_id=task["task_id"], citing_work_id=task["citing_work_id"], cited_work_id=task["cited_work_id"],
                citing_doi=task["citing_doi"], cited_registry_doi=task["cited_doi"], deposit_position=locs[0]["position"],
                reference_positions=locs, evidence_queries=sorted(queries), status=status, interpretation=note, **details)


def preprint_review(family, task, history_path, inputs):
    suffix = task["task_id"][-8:]
    pos, expected, status = PREPRINTS[suffix]
    occ, = [o for o in task["occurrences"] if o["source_id"] == "crossref" and family in o["family_identifiers"]]
    ref, parent, loc = locate(task, occ, inputs)
    history = read(history_path)
    inputs.add(history_path)
    revisions = sorted(history["records"], key=lambda r: int(r["version"]))
    if (loc["position"] != pos or doi(ref.get("DOI")) != family
            or [int(r["version"]) for r in revisions] != list(range(1, len(revisions) + 1))
            or not all(doi(r["doi"]) == family for r in revisions)):
        raise ValueError("Recheck release family, sequence and reference position " + suffix)
    citing_date = date_field(parent, "published")
    if not citing_date or len(citing_date) != 10:
        raise ValueError("Citing manifestation lacks day precision " + suffix)
    eligible = [r for r in revisions if r["date"] <= citing_date]
    printed = ref.get("article-title") or ref.get("unstructured") or ""
    matches = [r for r in eligible if norm(r["title"]) in norm(printed)]
    part = re.search(r"v(\d+)\.\d+$", ref["key"])
    citing_revision = int(part.group(1)) if part else None
    selected = None
    if expected:
        hit, = matches
        if (str(hit["version"]) != expected or hit["date"] >= citing_date or task["citing_date"] != citing_date
                or doi(hit["published"]) != doi(task["cited_doi"]) or citing_revision not in (None, 1)
                or "biorxiv" not in repr(ref).casefold()):
            raise ValueError("Unsupported original preprint binding " + suffix)
        selected = dict(provider="bioRxiv", doi=family, revision=expected, date=hit["date"], title=hit["title"], query_id=history["query_id"])
        note = (f"施引书目第 {pos} 条明示 bioRxiv、题名和家族 DOI。以载有该条的施引版本发布日期 {citing_date} 为界，"
                f"可用修订中仅 {hit['date']} 的 v{expected} 与所印题名匹配，出版方同时关联到工单目标的期刊 DOI。")
        if expected == "2":
            note += "两次修订的题名不同，印出的题名对应第二版。"
    elif status == "later_citing_revision_only":
        if citing_revision not in (2, 3) or printed:
            raise ValueError("Re-examine citing list revision and printed title " + suffix)
        note = (f"施引条目键把第 {pos} 条定位在施引预印本 v{citing_revision} 的书目，仅给出被引家族 DOI。"
                "首发施引版本 v1 的对应条目和被引修订号仍待核实。")
    elif status == "same_title_revisions":
        if len(matches) < 2:
            raise ValueError("Re-examine temporal title competition " + suffix)
        note = (f"第 {pos} 条明确给出预印本家族和题名。载有该条的施引版本在 {citing_date} 发表，当日或此前已有"
                f"{len(matches)} 个同名修订可供对应，条目未给被引修订号。")
        if suffix == "61a9f663":
            note += f"作品层的 {task['citing_date']} 早于本条所在期刊版，条目所列 2019 年也可指预印本首发年份。"
        if suffix == "bd6ce747":
            note += "第二个同名修订与施引版本同日，登记信息无法区分日内先后。"
    else:
        if printed or citing_revision != 1 or len(eligible) != 2:
            raise ValueError("Re-examine DOI-only first citing list " + suffix)
        note = (f"施引预印本 v1 第 {pos} 条只印出家族 DOI。届时已有两个题名不同的修订，条目没有题名或版次可供区分。")
    return item(task, [loc], {loc["query_id"], history["query_id"]}, status, note, printed_family=family,
                citing_work_date=task["citing_date"], citing_manifestation_date=citing_date, citing_revision=citing_revision,
                publisher_history=[dict(revision=str(r["version"]),date=r["date"],title=r["title"],published_doi=r["published"]) for r in revisions],
                contemporary_title_matches=[str(r["version"]) for r in matches], exact_original_version=selected)


def editorial_review(task, dates, pubmed, inputs):
    suffix = task["task_id"][-8:]
    positions, note = EDITORIALS[suffix]
    entries = [locate(task, o, inputs) for o in task["occurrences"] if o["source_id"] == "crossref" and o["editorial_stage"]]
    locs = sorted((loc for _, _, loc in entries), key=lambda loc: loc["position"])
    if [loc["position"] for loc in locs] != positions:
        raise ValueError("Re-examine editorial stage positions " + suffix)
    target, = [r for r in dates["records"] if doi(r.get("DOI")) == doi(task["cited_doi"])]
    print_date, online_date = (date_field(target, f) for f in ("published-print", "published-online"))
    dates_note = "，".join(f"{k} {v}" for k, v in (("印刷", print_date), ("在线", online_date)) if v)
    if dates_note:
        note += f"目标 DOI 的 Crossref 登记日期为{dates_note}。"
    queries = {dates["query_id"], *(r["query_id"] for r in locs)}
    series_observations = []
    endpoint_conflict = None
    if suffix in SERIES_CASES or suffix == "3950953b":
        queries.add(pubmed["query_id"])
        registered = {r["pmid"]:r for r in pubmed["records"] if r["source"] == "MED"}
        if suffix == "75dbf5b4":
            for (position, pmid, page, printed_part), (ref, _, loc) in zip(
                    [(113, "9504843", "477-488", "I"), (114, "9504844", "489-500", "II")],
                    sorted(entries, key=lambda e: e[2]["position"]), strict=True):
                pm = registered[pmid]
                if (loc["position"] != position or pm["pageInfo"] != page or norm(pm["title"]) not in norm(ref["unstructured"])
                        or doi(ref["DOI"]) != doi(task["cited_doi"]) or ref.get("doi-asserted-by") != "crossref"):
                    raise ValueError("Re-examine printed series identity")
                series_observations.append(dict(position=position, part=printed_part, pmid=pmid, doi=pm["doi"],
                    pages=page, year=pm["pubYear"], title=pm["title"], indexed_doi=ref["DOI"], occurrence_id=loc["occurrence_id"]))
            if series_observations[0]["doi"] == doi(task["cited_doi"]) or series_observations[1]["doi"] != doi(task["cited_doi"]):
                raise ValueError("Unexpected historical series endpoint")
            edge_path = TEMP / "partitions/citation-edges/a6341240e3cbcb955db33b3b4de797a2b4daa1204259c5245636007e07459e11.jsonl"
            occurrence_path = TEMP / "partitions/reference-occurrences/de9322ad5f1371a929b1ccbbced6de5dd9f762681ab68d3910b967c294d1ad39.jsonl"
            inputs.update((edge_path, occurrence_path))
            def records(path):
                with path.open(encoding="utf-8") as stream:
                    yield from map(json.loads, stream)
            edge, = [r for r in records(edge_path) if r["edge_id"] == "CE-R12-63bf2be2838070765499"]
            loc_ids = {l["occurrence_id"] for l in locs}
            historical = [r for r in records(occurrence_path) if r["occurrence_id"] in loc_ids]
            if (set(edge["occurrence_ids"]) != loc_ids or len(historical) != 2
                    or any(r["cited_work_id"] != task["cited_work_id"] or r["verification_status"] != "source_supported"
                           for r in historical)):
                raise ValueError("Historical endpoints changed")
            endpoint_conflict = dict(task_id="T-R13-IDENT-NOWAK-113", edge_id=edge["edge_id"], conflicting_position=113,
                supported_position=114, original_target_work_id=task["cited_work_id"],
                original_edge_locator=edge["discovery_sources"][0]["evidence_locator"][0]["section"])
            note = ("第 113 条所印副题与 PubMed 系列 I 逐字对应，PMID 9504843，DOI 10.1007/s002210050304，477–488 页。"
                    "第 114 条对应系列 II，PMID 9504844，DOI 10.1007/s002210050305，489–500 页。Crossref 为两项都断言了系列 II 的 DOI。"
                    "规范边现有两个支持位置，第 114 条独立支持该边的系列 II 端点，第 113 条对该端点的归属有冲突，需另行绑定系列 I。"
                    "出版书目可区分这两篇作品，待刊稿修订号仍待核实。")
        elif suffix == "3950953b":
            pm = registered["1878774"]
            if doi(pm["doi"]) != doi(task["cited_doi"]) or pm["pubYear"] != "1991":
                raise ValueError("Fischer/Kirby chronology changed")
            series_observations.append(pm)
            note += "PubMed PMID 1878774 登记期刊发表年份为 1991 年，第 37 卷第 4 期，189–203 页；2008 年为 Crossref 在线日期。"
        else:
            pm = registered["7440805"]
            if doi(pm["doi"]) != doi(task["cited_doi"]):
                raise ValueError("Caviness journal identity changed")
            series_observations.append(pm)
            note += "PubMed PMID 7440805 登记为 Tangential organization，335–367 页。本次检索没有给出所印待刊分篇与该正式稿之间的对应关系。"
    return item(task, locs, queries,
                "series_identity_unresolved" if suffix in SERIES_CASES else "editorial_stage_unresolved", note,
                registry_dates=dict(published=date_field(target,"published"), print_date=print_date, online_date=online_date),
                target_registry_title=target["title"], pubmed_observations=series_observations, endpoint_conflict=endpoint_conflict, exact_original_version=None)


def prepare():
    if REPORT.exists():
        raise ValueError("This immutable review has been prepared")
    inputs = input_queries() | {SCREEN}
    items = []
    for family, tasks in sorted(family_cases().items()):
        paths = list(history_paths(family))
        if len(paths) != 1:
            raise ValueError("Expected one complete official history for " + family)
        items.extend(preprint_review(family, t, paths[0], inputs) for t in tasks)
    if {r["task_id"][-8:] for r in items} != set(PREPRINTS) or len(items) != len(PREPRINTS):
        raise ValueError("CP14 inherited family cohort changed")
    date_path, = [p for p in input_queries() if "EDITORIAL-DATES" in p.name and read(p)["status"] == "success"]
    dates = read(date_path)
    pub_path, = [p for p in input_queries() if "EDITORIAL-PUBMED" in p.name and read(p)["status"] == "success"]
    pubmed = read(pub_path)
    for task in read(SCREEN)["items"]:
        if task["task_id"][-8:] in EDITORIALS:
            items.append(editorial_review(task, dates, pubmed, inputs))
    items.sort(key=lambda r: r["task_id"])
    if len({r["task_id"] for r in items}) != len(PREPRINTS) + len(EDITORIALS):
        raise ValueError("Manual comparison membership changed")
    for n, row in enumerate(items, 1):
        row["ordinal"] = n
    counts = dict(Counter(r["status"] for r in items))
    counts.update(reviewed_items=len(items), inherited_r11_reviewed=len(PREPRINTS), inherited_r12_reviewed=len(EDITORIALS),
                  still_open=len(items)-counts.get("original_version_supported",0),
                  deposited_positions_reviewed=sum(len(r["reference_positions"]) for r in items), additional_external_requests=len(input_queries()))
    previously_supported = []
    inputs.update([OLD, DECISIONS, CACHED])
    frozen = {r["task_id"]: r for r in read(OLD)["items"]}
    for prior in (DECISIONS,CACHED):
        for comparison in read(prior)["items"]:
            chosen = comparison["exact_original_version"]
            if not chosen:
                continue
            task = frozen[comparison["task_id"]]
            occ, = [o for o in task["occurrences"] if o["occurrence_id"] == comparison["occurrence_id"] and o["source_id"] == "crossref"]
            _, parent, loc = locate(task, occ, inputs)
            published = date_field(parent, "published")
            history_path = OUT / (chosen["query_id"]+".json")
            inputs.add(history_path)
            family = [r for r in read(history_path)["records"] if doi(r.get("doi")) == doi(chosen["doi"])]
            work_eligible = sorted(str(r["version"]) for r in family if r["date"] <= task["citing_date"])
            source_eligible = sorted(str(r["version"]) for r in family if r["date"] <= published)
            if work_eligible != source_eligible or chosen["revision"] not in source_eligible:
                raise ValueError("Previously confirmed release needs re-review")
            previously_supported.append(dict(task_id=task["task_id"], prior_report=prior.relative_to(ROOT).as_posix(),
                cited_release=chosen["doi"]+"v"+chosen["revision"], citing_work_date=task["citing_date"],
                listing_publication_date=published, eligible_revisions=source_eligible, deposited_position=loc["position"]))
    if len(previously_supported) != 12:
        raise ValueError("Previously supported cohort changed")
    counts["prior_supported_chronology_checks"] = len(previously_supported)
    counts["reference_endpoint_conflict_tasks_added"] = 1
    write(REPORT, dict(run_id=RUN, checkpoint_id=CP, scope_id=SCOPE, reviewed_at_utc=stamp(), counts=counts, items=items, historical_chronology_checks=previously_supported,
                       input_receipts={p.relative_to(ROOT).as_posix():digest(p) for p in sorted(inputs)}))
    print(counts, flush=True)


class ReviewLedger(Ledger):
    checkpoint = CP
    id_prefix = "R13"
    run_id = RUN
    version_report = REPORT


def register(canonical, *, report_path=REPORT, ledger_type=ReviewLedger):
    report = read(report_path)
    for filename, expected in report["input_receipts"].items():
        path = ROOT / filename
        if digest(path) != expected:
            raise ValueError("Version source changed " + filename)
        canonical.input_paths.add(path)
    canonical.input_paths.add(report_path)
    ids = {item["task_id"] for item in report["items"]}
    ledger = ledger_type(ids, set())
    if set(ledger.latest) != ids or any(t["task_state"] == "verified_complete" for t in ledger.latest.values()):
        raise ValueError("Prior task state changed")
    ledger.cited(report)
    for item_row in report["items"]:
        old = ledger.latest[item_row["task_id"]]
        event = ledger.adds["tasks"][item_row["task_id"]]
        for k in ("unknown_since_utc", "deadline_at_utc"):
            if old.get(k) != event.get(k):
                raise ValueError("Original task clock changed " + item_row["task_id"])
        locs = item_row["reference_positions"]
        event["normalized_parameters"]["version_review_reference_positions"] = [str(r["position"]) for r in locs]
        event["supporting_record_ids"] = list(dict.fromkeys([*old["supporting_record_ids"], *event["supporting_record_ids"],
                                                           *(loc["occurrence_id"] for loc in locs)]))
        conflict = item_row.get("endpoint_conflict")
        if conflict:
            linked = item_row["pubmed_observations"]
            params = dict(occurrence_id=linked[0]["occurrence_id"], registry_doi=linked[0]["indexed_doi"],
                          printed_match_doi=linked[0]["doi"], printed_match_pmid=linked[0]["pmid"],
                          surviving_support_occurrence_id=linked[1]["occurrence_id"], edge_id=conflict["edge_id"],
                          original_version_task=item_row["task_id"])
            fix = ledger.task(conflict["task_id"], item_row["citing_work_id"], "reference_identity", item_row["interpretation"],
                              "needs_disambiguation", item_row["evidence_queries"], source_id="crossref")
            fix["normalized_parameters"] = params
            fix["cursor"] = "rebind_printed_series_I_position_113"
            fix["supporting_record_ids"] = list(dict.fromkeys([*fix["supporting_record_ids"], *[loc["occurrence_id"] for loc in locs], conflict["edge_id"]]))
            event["normalized_parameters"]["conflicting_occurrence_ids"] = [linked[0]["occurrence_id"]]
            event["normalized_parameters"]["endpoint_conflict_task"] = fix["task_id"]
    for dataset, rows in ledger.adds.items():
        for key, row in rows.items():
            if key in canonical.adds[dataset]:
                raise ValueError("Overlapping canonical version review " + key)
            canonical.add(dataset, row)
    return report["counts"]


if __name__ == "__main__":
    prepare()
