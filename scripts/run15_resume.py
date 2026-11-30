"""Verify or materialize the stable, breadth-first continuation from its SHA-bound input slices."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import subprocess
from search_run11_bibliography import ROOT, TEMP, SCOPE, digest, read, stamp
from run15_frontier import RUN, CP, STATE

TXDIR = TEMP/'reports'/(RUN+'-canonical')
INDEX = TEMP/'reports'/(RUN+'-next-frontier.json')


def encoded(row):
    return json.dumps(row,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()


def build():
    state=read(STATE)
    base=ROOT/state['source_frontier']
    if digest(base)!=state['source_frontier_sha256']:
        raise ValueError('Source queue differs from the startup receipt')
    frozen=read(base);original=frozen['worklist'];end=0;new=[];slices=[];stats=Counter();empty=[]
    for p in sorted(TXDIR.glob('*.json')):
        r=read(p);stop=r['next_index']
        if (r['starting_index']!=end or r['run_id']!=RUN or
                [x['task_id'] for x in r['coverage']]!=[o['task_id'] for o in original[end:stop]]):
            raise ValueError('Non-contiguous canonical queue at '+p.name)
        new.extend(r['discovered_worklist'])
        slices.append(dict(path=p.relative_to(ROOT).as_posix(),sha256=digest(p),collection='discovered_worklist',
                           count=len(r['discovered_worklist']),starting_index=end,next_index=stop))
        stats.update(r['added_counts'])
        for row in r['coverage']:
            if not sum(row['positions'].values()):empty.append(row['task_id'])
        end=stop
    pending=original[end:]+new
    pending.sort(key=lambda r:r['depth'])
    if len({o['task_id'] for o in pending})!=len(pending) or len({o['work_id'] for o in pending})!=len(pending):
        raise ValueError('Duplicate task or Work in continuation')
    if not set(frozen.get('admission_reviews',{}))<={o['work_id'] for o in pending}:
        raise ValueError('Historical admission hold missing')
    sha=hashlib.sha256()
    for o in pending:
        sha.update(encoded(o)+b'\n')
    return dict(format='sha256-bound-breadth-first-slices-v1',run_id=RUN,checkpoint_id=CP,scope_id=SCOPE,
                last_valid_checkpoint=state['start_checkpoint_id'],operational_base=state['operational_start_checkpoint_id'],
                original_queue=dict(path=state['source_frontier'],sha256=state['source_frontier_sha256'],collection='worklist',
                                    skip=end,total=len(original)),appended_queues=slices,
                ordering='Concatenate the remaining original rows and each appended collection in sequence, then stably sort by depth.',
                canonical_parents=end,remaining_original_parents=len(original)-end,new_recursive_parents=len(new),
                continuing_task_count=len(pending),worklist_sha256=sha.hexdigest(),hash_encoding='sorted-key compact UTF-8 JSON lines, LF',
                next_original_parent=original[end] if end<len(original) else None,next_parent=pending[0] if pending else None,
                by_depth=dict(sorted(Counter(o['depth'] for o in pending).items())),admission_reviews=frozen.get('admission_reviews',{}),
                run_added_counts=dict(stats),unrecovered_primary_empty_task_ids=empty),pending


def materialize_index(index, get):
    """Read each immutable input only through a caller-supplied filesystem or commit reader."""
    def bound(record):
        raw=get(record["path"])
        if hashlib.sha256(raw).hexdigest()!=record["sha256"]:
            raise ValueError("Changed frontier input " + record["path"])
        rows=json.loads(raw)[record["collection"]]
        if len(rows)!=record.get("total",record.get("count")):
            raise ValueError("Declared source length differs")
        return rows
    original=index["original_queue"];rows=bound(original)[original["skip"]:]
    for source in index["appended_queues"]:
        rows.extend(bound(source))
    rows.sort(key=lambda r:r["depth"])
    checksum=hashlib.sha256()
    for row in rows:checksum.update(encoded(row)+b"\n")
    if (len(rows)!=index["continuing_task_count"] or checksum.hexdigest()!=index["worklist_sha256"] or
        len({o["work_id"] for o in rows})!=len(rows) or len({o["task_id"] for o in rows})!=len(rows) or
        (rows[0] if rows else None)!=index["next_parent"]):
        raise ValueError("Materialized frontier failed independent verification")
    return rows


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--write-index',action='store_true')
    p.add_argument('--materialize',type=Path);args=p.parse_args()
    state,rows=build()
    if args.write_index:
        INDEX.write_bytes(encoded(state)+b'\n')
    else:
        if not INDEX.is_file() or encoded(read(INDEX))!=encoded(state):
            raise ValueError('Published index differs from the underlying frontier')
    if args.materialize:
        if args.materialize.resolve()==INDEX.resolve():raise ValueError('Use a separate path for the full worklist')
        with args.materialize.open('xb') as f:
            f.write(encoded({**state,'worklist':rows})+b'\n')
    print(state['canonical_parents'],state['continuing_task_count'],state['next_parent']['task_id'],state['worklist_sha256'])


if __name__=='__main__':main()
