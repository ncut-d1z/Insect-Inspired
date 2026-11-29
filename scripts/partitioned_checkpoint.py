"""Bind large checkpoint task cursors and unresolved task IDs to ordinary JSON files."""
import hashlib
import json
import sys
from pathlib import Path
from partitioned_research_json import bound_path, encode, metadata, put, records, sha, view_files, write_view

FORMAT = "partitioned-research-checkpoint-v1"
COLLECTIONS = {"task_cursor_state": "task_id", "unresolved_tasks": "task_id"}


def share_readonly_cursor(state, pool):
    """Reuse equal, common cursor objects only inside read-only checkpoint operations."""
    if 'cursor' not in state or state['cursor'] is not None or state.get('query_ids') != []:
        return state
    fields = tuple(sorted((k, v) for k, v in state.items() if k not in ('cursor', 'query_ids')))
    if any(type(v) not in (str, int, type(None)) for _, v in fields):
        return state
    cached = pool.get(fields)
    if cached is not None:
        return cached
    if len(pool) < 4096:
        pool[fields] = state
    return state


def logical_chunks(checkpoint):
    yield b"{"
    for i, key in enumerate(sorted(checkpoint)):
        if i:
            yield b","
        yield encode(key) + b":"
        if key == "task_cursor_state":
            yield b"{"
            for j, tid in enumerate(sorted(checkpoint[key])):
                if j:
                    yield b","
                yield encode(tid) + b":" + encode(checkpoint[key][tid])
            yield b"}"
        elif key == "unresolved_tasks":
            yield b"["
            for j, tid in enumerate(checkpoint[key]):
                if j:
                    yield b","
                yield encode(tid)
            yield b"]"
        else:
            yield encode(checkpoint[key])
    yield b"}\n"


def logical_binding(checkpoint):
    digest = hashlib.sha256()
    size = 0
    for chunk in logical_chunks(checkpoint):
        digest.update(chunk)
        size += len(chunk)
    return dict(logical_sha256=digest.hexdigest(), logical_bytes=size)


def write_checkpoint(path, checkpoint):
    path = Path(path)
    public = {k: v for k, v in checkpoint.items() if k not in COLLECTIONS}
    meta = {k: public[k] for k in ("scope_id", "checkpoint_id", "schema_version")}
    if public["checkpoint_id"] != path.stem or not set(checkpoint["unresolved_tasks"]) <= checkpoint["task_cursor_state"].keys():
        raise ValueError("Checkpoint path or task membership differs")
    queues = {
        **meta,
        "task_cursor_state": ({"task_id": k, "cursor_state": checkpoint["task_cursor_state"][k]} for k in sorted(checkpoint["task_cursor_state"])),
        "unresolved_tasks": ({"task_id": tid} for tid in checkpoint["unresolved_tasks"]),
    }
    # Bind each checkpoint state to an immutable index before changing its public entry.
    queue_entry = path.with_suffix("") / "queues.json"
    index = write_view(queue_entry, queues, COLLECTIONS)
    pointer = json.loads(queue_entry.read_bytes())
    # Historical checkpoint entries can still find their named index after a newer candidate moves queues.json.
    immutable = queue_entry.with_name("queues-" + pointer["index_sha256"] + ".json")
    put(immutable, queue_entry.read_bytes(), immutable=True)
    public.update(format=FORMAT, task_collections=immutable.relative_to(path.parent).as_posix(),
                  task_collections_sha256=sha(immutable.read_bytes()), **logical_binding(checkpoint))
    put(path, encode(public) + b"\n")
    return index


def load_checkpoint(path, public=None, *, readonly_cursors=False):
    path = Path(path)
    if public is None:
        public = json.loads(path.read_bytes())
    if public.get("format") != FORMAT:
        return public
    entry = bound_path(path.parent, public["task_collections"])
    if sha(entry.read_bytes()) != public["task_collections_sha256"]:
        raise ValueError("Checkpoint queue entry digest differs")
    index, folder = metadata(entry)
    if folder is None or set(index["collections"]) != set(COLLECTIONS) or any(public[k] != index["metadata"][k] for k in ("scope_id", "checkpoint_id", "schema_version")):
        raise ValueError("Checkpoint collections or scope differs")
    checkpoint = {k: v for k, v in public.items() if k not in ("format", "task_collections", "task_collections_sha256", "logical_bytes", "logical_sha256")}
    cursors = {}
    pool = {}
    for row in records(index, folder, "task_cursor_state"):
        state = row["cursor_state"]
        for field in ("task_state", "failure_reason", "review_condition"):
            if isinstance(state.get(field), str):
                state[field] = sys.intern(state[field])
        cursors[row["task_id"]] = share_readonly_cursor(state, pool) if readonly_cursors else state
    checkpoint["task_cursor_state"] = cursors
    checkpoint["unresolved_tasks"] = [r["task_id"] for r in records(index, folder, "unresolved_tasks")]
    if not set(checkpoint["unresolved_tasks"]) <= checkpoint["task_cursor_state"].keys() or logical_binding(checkpoint) != {k: public[k] for k in ("logical_bytes", "logical_sha256")}:
        raise ValueError("Checkpoint data differ from the public binding")
    return checkpoint


def checkpoint_files(path, public=None):
    path = Path(path)
    if public is None:
        public = json.loads(path.read_bytes())
    if public.get("format") != FORMAT:
        return [path]
    immutable = bound_path(path.parent, public["task_collections"])
    active = immutable.with_name("queues.json")
    if active.read_bytes() != immutable.read_bytes():
        raise ValueError("Checkpoint entry and active task collections differ")
    return [path, immutable, *view_files(active)]


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser(description="Verify a complete checkpoint and optionally reconstruct its original JSON object.")
    parser.add_argument("entry",type=Path)
    parser.add_argument("--output",type=Path,help="Write the verified logical checkpoint to a new file")
    args=parser.parse_args()
    checkpoint=load_checkpoint(args.entry)
    checkpoint_files(args.entry)
    binding=logical_binding(checkpoint)
    if args.output is not None:
        with args.output.open("xb") as dest:
            try:
                for part in logical_chunks(checkpoint):dest.write(part)
            except BaseException:
                dest.close()
                args.output.unlink(missing_ok=True)
                raise
    print(json.dumps({"checkpoint_id":checkpoint["checkpoint_id"],"status":checkpoint["status"],
                      "task_cursors":len(checkpoint["task_cursor_state"]),"unresolved_tasks":len(checkpoint["unresolved_tasks"]),**binding}))
