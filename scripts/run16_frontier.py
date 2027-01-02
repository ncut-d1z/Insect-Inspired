"""Acquire, reconcile and register ordered cohorts from the recovered CP17 frontier."""
import argparse
from difflib import SequenceMatcher
from functools import partial
import subprocess

from integrate_run10_references import source
from run10_reference_records import doi, norm, token
from run11_reference_inventory import receipt
from run11_source_limits import private_directory
from run12_canonical import hydrate, label, plan, rows
from run12_reference_search import deferred, run
from run13_insect_addendum import register as register_abstracts
from run14_recursive import committed
from run15_frontier import Canonical as PreviousCanonical
from run15_unidentified import alternate_search
from run9_metadata_transaction import apply_batch, install_files
from search_run11_bibliography import OUT, ROOT, SCOPE, TEMP, digest, read, request
from storage import iter_logical, matching_logical

RUN, CP = "RUN-0016", "CP-0018"
STATE = TEMP / "runs" / f"{RUN}.json"
REPORTS = TEMP / "reports" / f"{RUN}-batches"
PLANS = TEMP / "reports" / f"{RUN}-identities"
TRANSACTIONS = TEMP / "reports" / f"{RUN}-canonical"
IDENTITIES = "Q-RUN16-ID-"


class Canonical(PreviousCanonical):
    checkpoint = CP
    id_prefix = "R16"
    metadata_prefixes = (*PreviousCanonical.metadata_prefixes, IDENTITIES)

    @classmethod
    def metadata_files(cls, prefix):
        return sorted(committed(prefix)) if prefix == IDENTITIES else super().metadata_files(prefix)

    def resolve(self, raw, query_record, owner, relation):
        if (query_record["source_id"] == "crossref" and raw.get("volume-title")
                and not any(raw.get(key) for key in ("article-title", "chapter-title"))):
            identifier = doi(raw.get("DOI"))
            registered = [record for record, source in self.metas.get(identifier, ())
                          if source["source_id"] == "crossref" and record.get("doi") == identifier]
            chapter_titles = {record["title"] for record in registered if self.chapter_matches(raw, record)}
            if registered and len(chapter_titles) == 1 and all(
                self.chapter_matches(raw, record) for record in registered
            ):
                # The resolver must compare a chapter's identity with its chapter title.
                # Canonical registration still stores the unmodified source position.
                raw = {**raw, "chapter-title": next(iter(chapter_titles))}
        return super().resolve(raw, query_record, owner, relation)

    @staticmethod
    def chapter_matches(raw, record):
        authors = record.get("authors") or []
        surname = norm(authors[0].get("lastName")) if authors else ""
        initials = "".join(part[0] for part in (authors[0].get("firstName") or "").replace("-", " ").split()) if authors else ""
        author = norm(raw.get("author"))
        author_matches = author.startswith(surname) or author == norm(initials) + surname
        pages = str(record.get("pages") or "")
        first_page = pages.split("-", 1)[0].strip()
        title = norm(record.get("title"))
        volume = norm(raw["volume-title"])
        literal = norm(raw.get("unstructured"))
        # Crossref can register the series as the venue while the citing list names the volume.
        source_matches = (title in literal and volume in literal and title != volume
                          if literal else volume == norm(record.get("venue")))
        # A citation can omit the chapter title and give the volume and complete chapter page span.
        if literal and volume == norm(record.get("venue")) and "-" in pages:
            full_span = volume in literal and norm(pages) in literal
            source_matches = source_matches or (full_span and surname in literal)
            if not author_matches and source_matches and full_span and title in literal:
                # Require the chapter title and two corroborating coauthors when the lead name differs.
                coauthors = {norm(a.get("lastName")) for a in authors[1:]} - {surname}
                corroborating = {name for name in coauthors if len(name) >= 3 and name in literal}
                lead = norm(str(raw.get("author") or "").partition(" ")[0])
                author_matches = (len(corroborating) >= 2
                                  and SequenceMatcher(None, lead, surname, autojunk=False).ratio() >= 0.9)
        return (record.get("document_type") == "book-chapter" and bool(title)
                and bool(volume) and source_matches
                and str(raw.get("year") or "") == str(record.get("year") or "")
                and bool(first_page) and str(raw.get("first-page") or "").strip() == first_page
                and len(surname) >= 3 and author_matches)


def query(key, *args, cohort=None, **kwargs):
    if cohort and key.startswith("ID-"):
        key = f"ID-{cohort}-{key[3:]}"
    return request(key, *args, run_id=RUN, checkpoint=CP, **kwargs)


def keep_history(stage, deleted, head, guards, protected, relative):
    # Historical checkpoints refer to immutable partition paths.
    install_files(stage, set(), head, guards, protected, relative)


def merge_gap_coverage(ledger, coverage):
    if not coverage:
        return
    work_ids = {row["work_id"] for row in coverage}
    covers = ledger.adds["reference-coverage"]
    previous = {row["work_id"]: row for row in iter_logical("reference-coverage.jsonl")
                if row["work_id"] in work_ids}
    if previous.keys() != work_ids:
        raise ValueError("Missing historic empty-list coverage")
    for work_id, old in previous.items():
        if old["distinct_resolved_works"] or any(
            row["returned_positions"] for row in old["indexed_sources"].values()
        ):
            raise ValueError(f"Historical reference coverage is no longer empty {work_id}")
        new = covers.pop(work_id)
        sources = dict(old["indexed_sources"])
        for source_id, row in new["indexed_sources"].items():
            prior_queries = sources.get(source_id, {}).get("queries", [])
            sources[source_id] = {**row, "queries": list(dict.fromkeys([*prior_queries, *row["queries"]]))}
        merged = {**old, "indexed_sources": sources,
                  "distinct_resolved_works": new["distinct_resolved_works"],
                  "coverage_note": old["coverage_note"] + "补核匹配到索引条目。逐篇接口未返回原始参考文献串。"}
        ledger.modify("reference-coverage", old, merged)


def register_version_reviews(ledger, path, *, review_run_id=None):
    report = read(path)
    review_run_id = review_run_id or RUN
    items = report["items"]
    task_ids = {row["task_id"] for row in items}
    latest = {row["task_id"]: row for row in matching_logical("tasks.jsonl", {"task_id": task_ids})}
    ledger.latest.update(latest)
    version_ids = {(row["print_version"]["related_version_id"] if row.get("print_version")
                    else row["cited_version_id"]) for row in items if row["confirmed"]}
    versions = {row["version_id"]: row for row in iter_logical("versions.jsonl")
                if row["version_id"] in version_ids}
    for row in items:
        old = latest[row["task_id"]]
        if (old["event_sequence"] != row["previous_event"] or old["task_state"] != "needs_disambiguation"
                or old["entity_id"] != row["citing_work_id"]):
            raise ValueError(f"Version task changed {row['task_id']}")
        review_prefix = f"MR-R{int(RUN.split('-')[-1])}-PRINT-"
        review_id = review_prefix + token(row["task_id"])
        if review_id in old["supporting_record_ids"]:
            review_id = review_prefix + token(row["task_id"], old["event_sequence"])
        ledger.add("manual-reviews", dict(review_id=review_id, run_id=review_run_id,
            review_type="original_cited_version_bibliography", entity_id=old["entity_id"],
            reviewer="Codex 书目复核", recorded_at_utc=report["reviewed_at_utc"],
            artifact=path.relative_to(ROOT).as_posix(), notes=row["decision_zh"]))
        state = "verified_complete" if row["confirmed"] else old["task_state"]
        event = ledger.task(row["task_id"], old["entity_id"], old["task_type"],
                           row["decision_zh"], state, row["evidence_queries"], source_id=old["source_id"])
        event["supporting_record_ids"].extend(x for x in [review_id, row["occurrence_id"]]
                                                if x not in event["supporting_record_ids"])
        if row["confirmed"]:
            printing = row.get("print_version")
            if printing:
                digital = versions[printing["related_version_id"]]
                if digital["work_id"] != row["cited_work_id"] or doi(digital["identifiers"].get("doi") or digital["identifiers"].get("DOI")) != row["doi"]:
                    raise ValueError(f"Digital record changed {row['task_id']}")
                section = "Dated online journal publication" if printing.get("publication_medium") == "online" else "Print journal issue"
                identifiers = {"doi": row["doi"]}
                if publisher_query := printing.get("publisher_query"):
                    q = receipt(publisher_query)
                    if q["source_id"] != "publisher":
                        raise ValueError(f"Expected publisher bibliography {row['task_id']}")
                    locator = row["doi"]
                    url = "https://doi.org/" + locator
                elif openalex_query := printing.get("openalex_query"):
                    q = receipt(openalex_query)
                    locator = printing["openalex"]
                    url = "https://openalex.org/" + locator
                    matches = [record for record in q.get("records", [])
                               if record.get("id") == url]
                    if (q["source_id"] != "openalex" or q["status"] != "success"
                            or len(matches) != 1):
                        raise ValueError(f"Missing OpenAlex edition {locator}")
                    record = matches[0]
                    bib = record["biblio"]
                    if (doi(record["doi"]) != row["doi"]
                            or str(record["publication_year"]) != printing["year"]
                            or bib["volume"] != printing["volume"]
                            or bib.get("issue") != printing.get("issue")
                            or f"{bib['first_page']}-{bib['last_page']}" != printing["pages"]):
                        raise ValueError(f"OpenAlex issue changed {locator}")
                    identifiers["openalex"] = locator
                    section = "Indexed journal issue and pagination"
                else:
                    q = receipt(printing["med_query"])
                    identifiers["pmid"] = printing["pmid"]
                    locator = "MED:" + printing["pmid"]
                    url = f"https://europepmc.org/article/MED/{printing['pmid']}"
                src = source(q, locator, section, row["decision_zh"])
                volume = str(printing["volume"])
                if printing.get("issue"):
                    volume += f"({printing['issue']})"
                version = ledger.add("versions", dict(version_id=row["cited_version_id"],
                    work_id=row["cited_work_id"], version_type="version_of_record",
                    version_date=printing.get("version_date", printing["year"]), identifiers=identifiers,
                    source=src, url=url,
                    file_records=[], verification_status="source_supported",
                    related_version_ids=[digital["version_id"]], version_materialization="bibliographic_only",
                    field_states={}, notes=f"{printing['journal']} {printing['year']}, {volume}, {printing['pages']}"))
                versions[version["version_id"]] = version
            else:
                version = versions[row["cited_version_id"]]
            registered_doi = doi(version["identifiers"].get("doi") or version["identifiers"].get("DOI"))
            if version["work_id"] != row["cited_work_id"] or registered_doi != row["doi"]:
                raise ValueError(f"Cited version changed {row['task_id']}")
            event["cursor"] = None
            event["normalized_parameters"].update(cited_manifestation=version["version_id"],
                reviewed_target_work_id=version["work_id"], review_disposition="cited_journal_publication_supported")
            event["supporting_record_ids"].append(version["version_id"])
            if revision := row.get("citing_revision"):
                event["normalized_parameters"].update(citing_revision=f"v{revision['number']}",
                    citing_revision_date=revision["version_date"], original_reference_position=revision["reference_position"])
        if any(event.get(k) != old.get(k) for k in ("unknown_since_utc", "deadline_at_utc")):
            raise ValueError(f"Original task clock changed {row['task_id']}")
    return report["counts"]


def register(start, end, state_path, frontier_path, queue, *, focal_name=None, version_round=None,
             initial_cursor=0, inherited_identity_receipts=(), inherited_reviews=None):
    TRANSACTIONS.mkdir(exist_ok=True)
    prior = sorted(TRANSACTIONS.glob("*.json"), key=lambda p: int(p.stem.split("-", 1)[0]))
    if start != (read(prior[-1])["next_index"] if prior else initial_cursor):
        raise ValueError("Canonical cursor differs")
    data, inputs, lookups = rows(start, end, state_path=state_path, reports=REPORTS)
    cohort = label(start, end)
    plan_path = PLANS / f"{cohort}.json"
    inputs.add(plan_path)
    cohort_files = set(committed(f"{IDENTITIES}{cohort}-"))
    names = {p.stem for p in cohort_files}
    inherited_groups = {p.stem.split("-", 2)[2].rsplit("-A", 1)[0] for p in inherited_identity_receipts}
    for group in read(plan_path)["groups"]:
        provider = group["provider"]
        code = {"crossref": "CR", "europepmc": "EP", "openalex": "OA"}[provider]
        group_key = f"ID-{cohort}-{code}-{token(*group['ids'])}"
        key = f"{IDENTITIES}{group_key.removeprefix('ID-')}-A1"
        if key not in names and group_key not in inherited_groups and not deferred(provider, private_directory(RUN)):
            raise ValueError(f"Missing identity receipt {key}")
    lookups.update(cohort_files, inherited_identity_receipts)
    if RUN == "RUN-0016":
        focal_name = {0: "temizer", 384: "movshon", 640: "bastian", 768: "enriquez", 896: "ritzmann", 1024: "pansopha"}.get(start)
    reviews = inherited_reviews or {}
    focal = reviews.get("focal")
    if focal is None and focal_name:
        focal = TEMP / "reports" / f"{RUN}-{focal_name}-review.json"
    if focal:
        inputs.add(focal)
        focal_report = read(focal)
        evidence_only = set(focal_report.get("evidence_only_receipts", ()))
        for path, checksum in focal_report["input_receipts"].items():
            evidence = ROOT / path
            if digest(evidence) != checksum:
                raise ValueError(f"Focal evidence changed {path}")
            if path in evidence_only:
                inputs.add(evidence)
            else:
                lookups.add(evidence)
    for path, checksum in read(plan_path)["input_receipts"].items():
        evidence = ROOT / path
        if digest(evidence) != checksum:
            raise ValueError(f"Identity evidence changed {path}")
        inputs.add(evidence)
    gaps = []
    if RUN == "RUN-0016" and start == 512:
        gap_path = TEMP / "reports" / f"{RUN}-gap-attribution-input.json"
        gap = read(gap_path)
        inputs.add(gap_path)
        for name, checksum in gap["input_receipts"].items():
            evidence = ROOT / name
            if digest(evidence) != checksum:
                raise ValueError(f"Historical gap evidence changed {name}")
            lookups.add(evidence)
        for owner in gap["parents"]:
            index = receipt(owner["index_query"])
            ids = owner["index_ids"]
            refs = [{"openalex": identifier} for identifier in ids]
            page = (index, "index_ids", refs, owner["openalex"], list(range(1, len(ids) + 1)))
            prior = {"queue_position": None, "sources": []}
            extra = {"excluded_parent_identities": []}
            gaps.append((owner, prior, extra, {owner["index_query"], owner["literal_query"]}, [page]))
    if RUN == "RUN-0016":
        version_round = {512: "03", 640: "04", 896: "05"}.get(start)
    versions = reviews.get("versions")
    if versions is None and version_round:
        versions = TEMP / "reports" / f"{RUN}-version-review-{version_round}.json"
    if versions:
        inputs.add(versions)
        version_report = read(versions)
        query_run = version_report["run_id"] if "versions" in reviews else RUN
        evidence_only = set(version_report.get("evidence_only_receipts", ()))
        for name, checksum in version_report["input_receipts"].items():
            evidence = ROOT / name
            if digest(evidence) != checksum:
                raise ValueError(f"Cited-version evidence changed {name}")
            inputs.add(evidence)
            if name in evidence_only:
                continue
            if evidence.parent == OUT and evidence.name.startswith(f"Q-RUN{int(query_run[4:])}-"):
                lookups.add(evidence)
    for p in inputs | lookups:
        rel = p.relative_to(ROOT).as_posix()
        local = subprocess.check_output(["git", "hash-object", str(p)], cwd=ROOT)
        remote = subprocess.check_output(["git", "rev-parse", f"origin/main:{rel}"], cwd=ROOT)
        if local != remote:
            raise ValueError(f"Evidence not synchronized {rel}")
    ledger = Canonical(data + gaps, inputs, lookups)
    coverage = ledger.register(data)
    supplemental_coverage = ledger.register(gaps)
    merge_gap_coverage(ledger, supplemental_coverage)
    side_reviews = {}
    if focal:
        side_reviews[focal_name] = register_abstracts(ledger, report_path=focal,
            primary=focal_report["primary"], run_id=focal_report["run_id"] if "focal" in reviews else RUN,
            id_prefix=Canonical.id_prefix)
    if versions:
        side_reviews["versions"] = register_version_reviews(ledger, versions, review_run_id=query_run)
    ledger.account(lookups)
    additions = {k: list(v.values()) for k, v in ledger.adds.items() if v}
    counts = {k: len(v) for k, v in additions.items()}
    report = dict(run_id=RUN, scope_id=SCOPE, checkpoint_id=CP, starting_index=start,
                  next_index=end, next_original_parent=queue[end] if end < len(queue) else None,
                  created_at_utc=ledger.now, source_frontier=frontier_path, coverage=coverage,
                  supplemental_coverage=supplemental_coverage,
                  discovered_worklist=ledger.new_frontier, added_counts=counts, side_reviews=side_reviews,
                  input_receipts={p.relative_to(ROOT).as_posix(): digest(p) for p in ledger.input_paths})
    print("Canonical additions", counts, flush=True)
    target = (TRANSACTIONS / f"{cohort}.json").relative_to(ROOT).as_posix()
    apply_batch(ledger.changes, additions, report, target, allow_parallel_files=True,
                stage_publisher=keep_history)


def execute(mode, start, *, focal_name=None, version_round=None, previous_report=None):
    state_path = STATE.with_stem(f"{RUN}-extended") if RUN == "RUN-0016" and start >= 256 else STATE
    state = read(state_path)
    frontier = ROOT / state["source_frontier"]
    if digest(frontier) != state["source_frontier_sha256"]:
        raise ValueError("Changed source frontier")
    queue = read(frontier)["worklist"]
    end = min(start + 128, state["queue_count"])
    if start < 0 or start % 128 or end <= start or end > len(queue):
        raise ValueError("Use a saved ordered 128-parent cohort")
    if mode == "source":
        run(start, end - start, run_id=RUN, checkpoint=CP, state_path=state_path, reports=REPORTS,
            requester=query, previous_report=previous_report)
        alternate_search(queue[start:end], REPORTS / f"{label(start, end)}.json", query, RUN)
    elif mode == "plan":
        negatives = {}
        for prefix in Canonical.metadata_prefixes:
            for path in Canonical.metadata_files(prefix):
                receipt = read(path)
                if receipt["status"] == "success" and receipt.get("page_complete"):
                    for identifier in receipt.get("missing_identifiers", []):
                        negatives[receipt["source_id"], identifier] = path
        plan(start, end, state_path=state_path, reports=REPORTS, plans=PLANS, run_id=RUN, checkpoint=CP,
             canonical=Canonical, negative_cache=negatives)
    elif mode == "hydrate":
        cohort = label(start, end)
        groups = len(read(PLANS / f"{cohort}.json")["groups"])
        hydrate(start, end, 0, groups, plans=PLANS, run_id=RUN,
                requester=partial(query, cohort=cohort))
    else:
        register(start, end, state_path, state["source_frontier"], queue,
                 focal_name=focal_name, version_round=version_round,
                 initial_cursor=state.get("initial_parent_cursor", 0))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("source", "plan", "hydrate", "register"))
    parser.add_argument("start", type=int)
    args = parser.parse_args()
    execute(args.mode, args.start)
