"""CP15 deadline standby. The default path examines current data without writing."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import sys

ROOT = Path.cwd().resolve()
sys.path.insert(0, str(ROOT / "scripts"))
from advance_review_deadlines import (TERMINAL, encoded, git, logical_lines, logical_names,
    next_event, objects_with_paths, replace_status_tokens, require, row_id, sha, utc, write_parts)
from run9_metadata_transaction import apply_batch, install_files, stamp_file

RUN, CP = "RUN-0013", "CP-0015"
STATE = "temp/runs/RUN-0013.json"
MANIFEST = "temp/partitions/manifest.json"
EXAMPLES = {
    "T-RUN09-F-5073ce421eb0fbda62",
    "T-RUN09-F-2b9796b6f8707e6349", "T-RUN09-F-8f33e3a6036f730077", "T-RUN09-F-0f9cec34b0cf2373ad",
    "T-RUN09-F-9f22a97ed9b513b9a6",
    "T-RUN09-F-d2788f8f819e55245f", "T-RUN09-F-6314ea2b380dfebc81",
    "T-BIB-REVIEW-PRJ-CONGENTO-LISBOA-01-0145-FEDER-022170-outputs",
    "T-BIB-F-117777ed124966b0a7", "T-BIB-F-e938ad2b41eafa0b22",
}


def clocks(manifest):
    sequences = {}
    clock_values = {}
    for ordinal, line in enumerate(logical_lines(ROOT, "tasks", manifest)):
        task = json.loads(line)
        key, sequence = task["task_id"], task["event_sequence"]
        require(sequence > sequences.get(key, 0), "Non-increasing task sequence " + key)
        sequences[key] = sequence
        since, end = task.get("unknown_since_utc"), task.get("deadline_at_utc")
        previous = clock_values.get(key)
        if previous is not None:
            require(previous[:2] == (since, end), "Inherited clock changed " + key)
        if since:
            clock_values[key] = (since, end, task["task_state"], task.get("overdue") is True
                                 and task.get("priority") in {"high", "critical"}, ordinal)
    return clock_values


def inspect_fields(manifest, targets):
    # Escaped legacy fields take the general path. Plain ISO clocks can be excluded
    # before decoding an unrelated multi-kilobyte bibliographic row.
    clocks_in_scope = {v[0].encode('utf8') for v in targets.values()}
    clock_field = re.compile(rb'"unknown_since_utc"\s*:\s*"([^"\\]+)"')
    changes = defaultdict(dict)
    details = []
    for dataset in logical_names(ROOT, manifest):
        if dataset == "tasks":
            continue
        for ordinal, raw in enumerate(logical_lines(ROOT, dataset, manifest)):
            if b'"unknown"' not in raw or b'"review_task_id"' not in raw:
                continue
            if b'\\u' not in raw and not any(match[1] in clocks_in_scope for match in clock_field.finditer(raw)):
                continue
            before = json.loads(raw)
            leaves = []
            for pointer, state in objects_with_paths(before):
                key = state.get("review_task_id")
                if state.get("status") != "unknown" or key not in targets:
                    continue
                since, deadline = targets[key][:2]
                require(state["unknown_since_utc"] == since, "Field clock differs " + key)
                leaves.append(dict(pointer=pointer + "/status", review_task_id=key,
                                   unknown_since_utc=since, deadline_at_utc=deadline))
            if not leaves:
                continue
            original_id = row_id(dataset, before, ordinal)
            revised_raw = replace_status_tokens(raw, [leaf["pointer"] for leaf in leaves])
            after = json.loads(revised_raw)
            require(encoded(after) == revised_raw, "Legacy byte layout needs exact token staging: " + original_id)
            require(original_id not in changes[dataset], "Non-unique reviewed entity " + original_id)
            changes[dataset][original_id] = (before, after)
            details.append(dict(dataset=dataset, id=original_id, line_index=ordinal, before_line_sha256=sha(raw),
                                after_line_sha256=sha(revised_raw), changes=leaves))
    return changes, details


def events_for(manifest, targets, evaluated):
    wanted = {v[4]: key for key, v in targets.items() if not v[3]}
    events, details = {}, {}
    if not wanted:
        return events, details
    for ordinal, line in enumerate(logical_lines(ROOT, "tasks", manifest)):
        key = wanted.get(ordinal)
        if key is None:
            continue
        previous = json.loads(line)
        require(previous["task_id"] == key and previous["task_state"] not in TERMINAL, "Task owner or state changed")
        event = next_event(previous, evaluated)
        event["checkpoint_id"] = CP
        events[key] = event
        details[key] = dict(task_id=key, before_line=ordinal, before_sha256=sha(line), after_sha256=sha(encoded(event)),
                            event_sequence=event["event_sequence"], unknown_since_utc=event["unknown_since_utc"],
                            deadline_at_utc=event["deadline_at_utc"])
    require(set(events) == set(wanted.values()), "Previous task records missing")
    return events, details


def main():
    global RUN, CP, STATE
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--apply", action="store_true")
    group.add_argument("--inspect-examples", action="store_true")
    parser.add_argument("--receipt-id")
    parser.add_argument("--run-id", choices=("RUN-0013","RUN-0014"), default="RUN-0013")
    args = parser.parse_args()
    RUN=args.run_id
    STATE="temp/runs/"+RUN+".json"
    require(Path(git(ROOT, "rev-parse", "--show-toplevel").decode().strip()).resolve() == ROOT, "Run in repository root")
    head = git(ROOT, "rev-parse", "HEAD").decode().strip()
    state_bytes = (ROOT / STATE).read_bytes()
    run = json.loads(state_bytes)
    CP=run["target_checkpoint_id"]
    parent={"RUN-0013":"CP-0014","RUN-0014":"CP-0015"}[RUN]
    require(run["run_id"] == RUN and run["scope_id"] == "SCOPE-0001" and run["start_checkpoint_id"] == parent,
            "Wrong run, scope or parent")
    git(ROOT, "merge-base", "--is-ancestor", run["start_commit_sha"], head)
    manifest_bytes = (ROOT / MANIFEST).read_bytes()
    manifest = json.loads(manifest_bytes)
    if args.apply:
        require(run["status"] in ("active", "running", "checkpoint_preparation"), "Maintenance requires an open run")
        require(args.receipt_id and len(args.receipt_id) == 32 and all(c in "0123456789abcdef" for c in args.receipt_id),
                "Use the PowerShell publisher's unique receipt identifier")
        candidate = ROOT / "temp/snapshots/checkpoints" / (CP+".json")
        require(not candidate.exists() or json.loads(candidate.read_bytes())["status"] == "invalid", "Checkpoint already sealed")
        require(not git(ROOT, "status", "--porcelain").strip(), "Unpublished work requires independent synchronization")
    latest = clocks(manifest)
    now = datetime.now(timezone.utc)
    evaluated = now.isoformat().replace("+00:00", "Z")
    due, future = {}, Counter()
    opened = 0
    for key, clock in latest.items():
        since, end, status, upgraded, ordinal = clock
        if status in TERMINAL:
            continue
        opened += 1
        begin, deadline = utc(since), utc(end)
        require(begin <= deadline <= begin + timedelta(hours=24), "Invalid deadline " + key)
        if deadline <= now:
            due[key] = clock
        else:
            future[deadline] += 1
    if args.inspect_examples:
        require(EXAMPLES <= set(latest), "A real example task is absent")
        examples = {key: latest[key] for key in EXAMPLES}
        changes, details = inspect_fields(manifest, {**due, **examples})
        linked = {leaf["review_task_id"] for row in details for leaf in row["changes"]}
        require(EXAMPLES <= linked, "An example has no corresponding current unknown field")
        from gates import validate
        schema_registry = json.loads((ROOT / "temp/schema.json").read_bytes())["x-entity-files"]
        for dataset, records in changes.items():
            for old, new in records.values():
                validate(schema_registry[dataset + ".jsonl"], new)
        require((ROOT / MANIFEST).read_bytes() == manifest_bytes, "Canonical generation changed during inspection")
        print(json.dumps(dict(mode="read_only_examples", utc=evaluated, examples=len(examples),
              current_due_tasks_requiring_first_escalation=sum(not v[3] for v in due.values()),
              current_due_unknown_leaves=sum(l["review_task_id"] in due for d in details for l in d["changes"]),
              field_pointers=[(d["id"], l["pointer"], l["review_task_id"])
              for d in details for l in d["changes"] if l["review_task_id"] in examples], additional_requests=0), ensure_ascii=False))
        return
    changes, fields = inspect_fields(manifest, due)
    events, event_details = events_for(manifest, due, evaluated)
    next_deadline = min(future).isoformat().replace("+00:00", "Z") if future else None
    report = dict(run_id=RUN, scope_id=run["scope_id"], target_checkpoint=CP, parent_checkpoint=run["start_checkpoint_id"],
                  evaluated_at_utc=evaluated, open_unknowns=opened, due=len(due), task_events=len(events),
                  field_transitions=sum(len(x["changes"]) for x in fields), next_deadline_at_utc=next_deadline,
                  changed_records_by_dataset={name: len(records) for name, records in changes.items()}, maintenance_only=True,
                  external_requests=0, manual_reviews=0, new_assessments=0, new_works=0)
    print(json.dumps(report, ensure_ascii=False), flush=True)
    require((ROOT / MANIFEST).read_bytes() == manifest_bytes, "Canonical generation changed during scan")
    if not args.apply or not (events or fields):
        return
    require(git(ROOT, "rev-parse", "HEAD").decode().strip() == head and (ROOT / STATE).read_bytes() == state_bytes,
            "Research revision or run changed before installation")
    prefix = "temp/reports/" + RUN + "-deadlines-" + args.receipt_id
    report_path = prefix + ".json"
    report["input_receipts"] = {STATE: sha(state_bytes)}
    report["implementation_sha256"] = sha(Path(__file__).read_bytes())

    def install_with_details(stage, deleted, transaction_head, guards, protected, relative):
        require(transaction_head == head and git(ROOT, "rev-parse", "HEAD").decode().strip() == head,
                "Transaction parent changed")
        require((ROOT / MANIFEST).read_bytes() == manifest_bytes, "Canonical manifest changed before installation")
        receipt = json.loads((stage / "files" / report_path).read_bytes())
        expected = {name: {x["id"]:(x["before_line_sha256"], x["after_line_sha256"])
                           for x in fields if x["dataset"] == name} for name in changes}
        for name, pairs in expected.items():
            bindings = receipt["datasets"][name]["replacements"]
            require({x["id"]:(x["before_sha256"], x["after_sha256"]) for x in bindings} == pairs,
                    "Detailed field hashes differ from installed rows " + name)
        require(set(receipt["datasets"].get("tasks", {}).get("appended_ids", [])) == set(events),
                "Registered task event IDs differ")
        receipt["field_change_parts"] = write_parts(stage, prefix, "fields", fields)
        receipt["task_event_parts"] = write_parts(stage, prefix, "events", (event_details[k] for k in sorted(events)))
        added_paths = [x["path"] for part in ("field_change_parts", "task_event_parts") for x in receipt[part]]
        require(all(not (ROOT / path).exists() for path in added_paths), "Existing maintenance detail paths")
        stamp_file(stage, report_path, receipt)
        install_files(stage, deleted, head, guards, protected + added_paths, relative + added_paths)

    additions = {"tasks": [events[key] for key in sorted(events)]} if events else {}
    apply_batch(changes, additions, report, report_path, allow_parallel_files=True, stage_publisher=install_with_details)


if __name__ == "__main__":
    main()
