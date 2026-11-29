"""Apply the CP15 printed-chapter identity correction after all eight source batches."""
from collections import defaultdict

from integrate_run10_references import Batch
from run13_p3 import CP, RUN, TRANSACTIONS, label
from run9_metadata_transaction import apply_batch
from search_run11_bibliography import ROOT, SCOPE, TEMP, digest, read, stamp
from storage import matching_logical


TRANSACTION = TEMP / "reports/RUN-0013-chapter-correction-transaction.json"


class CorrectionLedger(Batch):
    checkpoint = CP

    def __init__(self, work_ids, input_paths):
        self.adds = defaultdict(dict)
        self.changes = defaultdict(dict)
        self.now = stamp()
        self.input_paths = set(input_paths)
        self.latest = {
            event["task_id"]: event
            for event in matching_logical("tasks.jsonl", {"entity_id": set(work_ids)})
        }


def register():
    import run13_chapter_regression as review

    final_batch = TRANSACTIONS / (label(896, 1024) + ".json")
    if not final_batch.is_file() or read(final_batch)["next_index"] != 1024:
        raise ValueError("The complete selected frontier must precede this correction")
    if TRANSACTION.exists():
        raise ValueError("A chapter correction transaction already exists")
    ledger = CorrectionLedger(review.affected_work_ids, {review.REPORT, final_batch})
    decision = review.register(ledger)
    added = {name: list(records.values()) for name, records in ledger.adds.items() if records}
    changed = {name: records for name, records in ledger.changes.items() if records}
    if len(added.get("manual-reviews", [])) != 1 or added.get("works") or added.get("citation-edges"):
        raise ValueError("Unexpected scope in the correction of this historical position")
    if len(changed.get("reference-occurrences", {})) != 1 or len(changed.get("citation-edges", {})) != 1:
        raise ValueError("Expected a single reviewed book citation and its previous edge")
    report = dict(
        run_id=RUN, scope_id=SCOPE, checkpoint_id=CP, created_at_utc=ledger.now,
        side_reviews={"run13_chapter_regression": decision},
        corrected_occurrence_ids=sorted(changed["reference-occurrences"]),
        corrected_edge_ids=sorted(changed["citation-edges"]),
        task_event_ids=[row["task_id"] for row in added.get("tasks", [])],
        manual_review_ids=[row["review_id"] for row in added["manual-reviews"]],
        added_counts={name: len(records) for name, records in added.items()},
        input_receipts={path.relative_to(ROOT).as_posix(): digest(path) for path in sorted(ledger.input_paths)},
    )
    apply_batch(changed, added, report, TRANSACTION.relative_to(ROOT).as_posix(), allow_parallel_files=True)
    print(report["corrected_occurrence_ids"], report["corrected_edge_ids"], report["added_counts"], flush=True)


if __name__ == "__main__":
    register()
