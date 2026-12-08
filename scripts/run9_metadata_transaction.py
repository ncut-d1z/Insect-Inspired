"""Publish a reviewed RUN9 metadata batch while preserving existing partition boundaries."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from time import monotonic

from advance_review_deadlines import transaction_directory
from escalate_unknown_run7 import CAP, IDS, encoded, git, info, parts_for, publish, require, require_clean_inputs, sha
from storage import frozen_export_paths, partition_payload, unpack
import gates

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/"temp"


def read(name):
    return json.loads((ROOT/name).read_bytes())


def stamp_file(stage, name, obj):
    path=stage/"files"/name
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes((json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False)+"\n").encode())


def stage_rows(stage, name, changes, additions, old_manifest, new_manifest, guards):
    previous=parts_for(name,old_manifest)
    previous_paths={p["path"]: p for p in previous}
    sequence=[]
    combined=hashlib.sha256()
    count=0
    seen=set()
    added_ids={r[IDS[name]]:r for r in additions}
    require(len(added_ids)==len(additions),"Duplicate added IDs in "+name)
    wanted={key.encode("utf-8") for key in set(added_ids)|set(changes)}
    head_id=re.compile(rb'^\s*\{\s*"'+re.escape(IDS[name].encode())+rb'"\s*:\s*"([A-Za-z0-9._:/+@-]+)"')
    preexisting={}
    seen_changes=[]
    def output(data):
        nonlocal count
        if not data:return
        digest=sha(data); n=sum(bool(l) for l in data.splitlines())
        dest=name+".jsonl" if not sequence else "partitions/"+name+"/"+digest+".jsonl"
        path=stage/"files/temp"/dest; path.parent.mkdir(parents=True,exist_ok=True)
        prior=previous_paths.get(dest, {})
        if prior.get("sha256")==digest:
            descriptor=prior
        else:
            payload,descriptor=partition_payload(name,dest,data,n,digest)
            if not (BASE/dest).is_file() or (BASE/dest).read_bytes()!=payload:
                path.write_bytes(payload)
        sequence.append(descriptor)
        combined.update(data);count+=n
    for i,p in enumerate(previous):
        relative="temp/"+p["path"]
        stored=(ROOT/relative).read_bytes()
        guards[relative]=info(stored)
        raw=unpack(stored,p)
        buf=bytearray()
        def consume(line):
            nonlocal buf
            require(len(line)<=CAP,"One row exceeds the partition limit")
            if buf and len(buf)+len(line)>CAP:
                output(bytes(buf));buf=bytearray()
            buf.extend(line)
        for line in raw.splitlines(keepends=True):
            # Older rows can use other whitespace, key order, escapes or alphabets.
            # Decode those normally. An unescaped leading ID is a lossless prefix test.
            k=head_id.match(line)
            if k and k[1] not in wanted:
                consume(line)
                continue
            r=json.loads(line)
            key=r[IDS[name]]
            if key in added_ids:
                require(name=="tasks","ID already exists: "+key)
                preexisting[key]=r
            if key in changes:
                before,after=changes[key]
                require(key not in seen and before==r and after[IDS[name]]==key,"Unbound previous value: "+key)
                revised=encoded(after);seen.add(key)
                seen_changes.append(dict(id=key,before_sha256=sha(line),after_sha256=sha(revised)))
                consume(revised)
            else:consume(line)
        if i==len(previous)-1:
            for r in additions:
                key=r[IDS[name]]
                if name=="tasks":
                    old=preexisting.get(key)
                    require(r["event_sequence"]==(old["event_sequence"]+1 if old else 1),"Task event order "+key)
                    if old and old.get("unknown_since_utc"):
                        require(all(old[k]==r[k] for k in ("unknown_since_utc","deadline_at_utc")),"Reset field clock")
                consume(encoded(r))
        output(bytes(buf))
    require(seen==set(changes),"Missing prior rows in "+name)
    if len(sequence)>1 or name+".jsonl" in old_manifest["datasets"] or any(p.get("storage") for p in sequence):
        new_manifest["datasets"][name+".jsonl"]=dict(logical_records=count,logical_sha256=combined.hexdigest(),parts=sequence)
    return dict(logical_records=count,logical_sha256=combined.hexdigest(),replacements=seen_changes,appended_ids=list(added_ids))


def validate_records(schema, records):
    for record in records:
        gates.validate(schema,record)


def prepare_dataset(stage, name, changes, additions, old_manifest, schema):
    guards = {}
    manifest = {"datasets":{}}
    if schema:
        validate_records(schema,(pair[1] for pair in changes.values()))
        validate_records(schema,additions)
    binding = stage_rows(stage,name,changes,additions,old_manifest,manifest,guards)
    return name,binding,manifest["datasets"],guards


def install_files(stage, deleted, head, guards, clean_paths, relative):
    publish(ROOT, stage, deleted, head, guards, clean_paths=clean_paths)
    if os.name == "nt":
        for name in relative:
            path = (ROOT / name).resolve()
            require(path.is_relative_to(BASE) and path.is_file() and not path.is_symlink(), "Unexpected ACL target")
            subprocess.run(["icacls", str(path), "/reset"], check=True, stdout=subprocess.DEVNULL)


def apply_batch(changes,adds,report,report_path,extra_outputs=None,*,allow_parallel_files=False,stage_publisher=None):
    from copy import deepcopy
    preparation_started = monotonic()
    require(not (ROOT/report_path).exists(),"Locate the existing transaction receipt")
    clean_paths = None
    if allow_parallel_files:
        inputs = sorted(report.get("input_receipts", {}))
        for i in range(0, len(inputs), 64):
            git(ROOT,"ls-files","--error-unmatch","--",*inputs[i:i+64])
        clean_paths = ["temp/partitions", ":(top,glob)temp/*.jsonl", "temp/schema.json",
                       "temp/snapshots/scope.json", report_path, *inputs, *(extra_outputs or {})]
        if report.get("run_id"):
            clean_paths.append("temp/runs/"+report["run_id"]+".json")
        if report.get("source_frontier"):
            clean_paths.append(report["source_frontier"])
    require_clean_inputs(ROOT,clean_paths)
    head=git(ROOT,"rev-parse","HEAD").decode().strip()
    old=read("temp/partitions/manifest.json"); new=deepcopy(old)
    guards={"temp/partitions/manifest.json":info((BASE/"partitions/manifest.json").read_bytes())}
    for p in report.get("input_receipts",{}):
        guards[p]=info((ROOT/p).read_bytes())
        require(guards[p]["sha256"]==report["input_receipts"][p],"Source receipt changed")
    registry=read("temp/schema.json")["x-entity-files"]
    with transaction_directory(ROOT) as stage:
        bindings={}
        names = sorted(set(changes)|set(adds))
        def arguments(name):
            schema = registry.get(name+".jsonl") or ("entity_export_relation" if name=="project-relations" else None)
            return stage,name,changes.get(name,{}),adds.get(name,[]),old,schema
        def collect(result):
            name,binding,entries,validated = result
            bindings[name] = binding
            new["datasets"].update(entries)
            guards.update(validated)
        if stage_publisher and len(names)>1:
            from concurrent.futures import ProcessPoolExecutor
            with ProcessPoolExecutor(max_workers=min(3,len(names))) as workers:
                # Large Works can dominate a whole process. Validate independent groups
                # before installing any files, retaining every original schema and check.
                validations = []
                for name in names:
                    _,_,updates,rows,_,schema = arguments(name)
                    if schema:
                        records = [*(pair[1] for pair in updates.values()),*rows]
                        for offset in range(0,len(records),256):
                            validations.append(workers.submit(validate_records,schema,records[offset:offset+256]))
                for validation in validations:
                    validation.result()
                files = [workers.submit(prepare_dataset,*arguments(name)[:-1],None) for name in names]
                for job in files:
                    collect(job.result())
        else:
            for name in names:
                collect(prepare_dataset(*arguments(name)))
        stamp_file(stage,"temp/partitions/manifest.json",new)
        report.update(before_commit=head,datasets=bindings,checkpoint_status="pending_validation")
        stamp_file(stage,report_path,report)
        for p,data in (extra_outputs or {}).items():
            if (ROOT/p).exists():guards[p]=info((ROOT/p).read_bytes())
            stamp_file(stage,p,data)
        before={p["path"] for d in old["datasets"].values() for p in d["parts"]}
        after={p["path"] for d in new["datasets"].values() for p in d["parts"]}
        relative=[p.relative_to(stage/"files").as_posix() for p in (stage/"files").rglob("*") if p.is_file()]
        deleted = {"temp/"+n for n in before-after-frozen_export_paths(BASE) if n.startswith("partitions/")}
        if stage_publisher:
            print("Schema-validated and built", len(relative), "files", "outside_lock_seconds", round(monotonic()-preparation_started,2), flush=True)
            stage_publisher(stage, deleted, head, guards, clean_paths, relative)
        else:
            install_files(stage, deleted, head, guards, clean_paths, relative)
    return bindings
