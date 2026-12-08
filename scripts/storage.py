"""Snapshot JSONL partition transport. Records and IDs do not change."""
from pathlib import Path
import json,hashlib,re
from task_defaults import AUTHOR_ENCODING, ENCODING, TRANSPORT_PREFIXES, WORK_ENCODING, pack, unpack

REPO = Path(__file__).resolve().parents[1]
TEMP = REPO / 'temp'


def logical_parts(name, base=TEMP):
    manifest = Path(base) / 'partitions/manifest.json'
    if manifest.exists():
        dataset = json.loads(manifest.read_bytes())['datasets'].get(name)
        if dataset is not None:
            return dataset['parts']
    return [{'path': name}]


def logical_paths(name, base=TEMP):
    return [Path(base) / part['path'] for part in logical_parts(name, base)]


def frozen_export_paths(base=TEMP):
    """Keep content-addressed paths that are still used by a frozen export."""
    catalog = Path(base) / 'export-rebuild/catalog.json'
    if not catalog.is_file():
        return set()
    objects = json.loads(catalog.read_bytes())['objects']
    return {entry['path'].removeprefix('temp/') for entry in objects.values()
            if entry['path'].startswith('temp/partitions/')}


def read_part(base, part):
    return unpack((Path(base) / part['path']).read_bytes(), part)


def partition_payload(name, path, raw, count, checksum=None):
    info = dict(path=path, bytes=len(raw), records=count,
                sha256=checksum or hashlib.sha256(raw).hexdigest())
    encoding = {'tasks': ENCODING, 'works': WORK_ENCODING, 'authors': AUTHOR_ENCODING}.get(name.removesuffix('.jsonl'))
    return pack(raw, info, encoding) if encoding is not None else (raw, info)


def iter_part_lines(base, part, *, candidate=None):
    path = Path(base) / part['path']
    if part.get('storage'):
        yield from unpack(path.read_bytes(), part, candidate=candidate).splitlines(keepends=True)
    else:
        with path.open('rb') as source:
            first = source.readline()
            if first.startswith(TRANSPORT_PREFIXES):
                raise ValueError('Task transport has no manifest binding: ' + part['path'])
            if first:
                yield first
            yield from source


def iter_logical(name, base=TEMP, *, decode=json.loads):
    for part in logical_parts(name, base):
        for line in iter_part_lines(base, part):
            if line.strip():
                yield decode(line.decode('utf-8'))

# These exact prefixes contain only top-level scalar fields. Other key orders,
# escaped keys and non-string values take the ordinary complete JSON decoder.
_JSON_FIELD = rb'"\s*:\s*"([^"\\]*)"\s*'
_JSON_NEXT = rb',\s*"'
_PREFIX_FIELDS = {
    'works.jsonl': ('work_id',),
    'tasks.jsonl': ('task_id','entity_type','entity_id'),
    'discovery-paths.jsonl': ('discovery_id','scope_id','work_id'),
    'citation-edges.jsonl': ('edge_id','citing_key'),
    'reference-occurrences.jsonl': ('occurrence_id',),
}
_PREFIXES = {name:re.compile(rb'^\s*\{\s*"' + _JSON_NEXT.join(key.encode() + _JSON_FIELD for key in fields))
             for name,fields in _PREFIX_FIELDS.items()}


def prefix_candidate(name, matching):
    fields = _PREFIX_FIELDS[name]
    if not matching.keys() <= set(fields):
        raise ValueError('Unindexed selection fields for '+name)
    pattern = _PREFIXES[name]
    wanted = [(fields.index(field)+1,{s.encode('utf8') for s in values}) for field,values in matching.items()]
    def candidate(raw):
        match = pattern.match(raw)
        return not match or any(match[group] in values for group, values in wanted)
    return candidate


def row_predicate(name, matching):
    candidate = prefix_candidate(name, matching)

    def select(raw):
        if not candidate(raw):
            return None
        parsed = json.loads(raw)
        return parsed if any(parsed.get(field) in values for field, values in matching.items()) else None
    return select


def matching_logical(name, matching, base=TEMP):
    if not any(matching.values()):
        return
    select = row_predicate(name, matching)
    # Omitted values never intersect the indexed key prefix.
    candidate = prefix_candidate(name, matching) if name in ('tasks.jsonl', 'works.jsonl') else None
    for part in logical_parts(name, base):
        for raw in iter_part_lines(base, part, candidate=candidate):
            if raw.isspace():
                continue
            row = select(raw)
            if row is not None:
                yield row


def read_logical(name,base=TEMP):
 return list(iter_logical(name,base))

def replace_logical(name,rows,base=TEMP):
 """Replace one unpublished logical dataset and update its content-addressed parts."""
 base=Path(base);p=base/name;mp=base/'partitions/manifest.json';m=json.loads(mp.read_text()) if mp.exists() else None
 raw=''.join(json.dumps(x,ensure_ascii=False,separators=(',',':'),allow_nan=False)+'\n' for x in rows).encode();old=m['datasets'].get(name) if m else None
 if not old:
  p.write_bytes(raw);return
 cap=m['partition_target_bytes'];parts=[];buf=[];size=0;chunks=[]
 for line in raw.splitlines(keepends=True):
  if buf and size+len(line)>cap:chunks.append(b''.join(buf));buf=[];size=0
  buf.append(line);size+=len(line)
 if buf:chunks.append(b''.join(buf))
 for i,b in enumerate(chunks):
  h=hashlib.sha256(b).hexdigest();q=p if i==0 else base/'partitions'/p.stem/(h+'.jsonl')
  payload,part=partition_payload(name,str(q.relative_to(base)),b,len(b.splitlines()),h)
  q.parent.mkdir(exist_ok=True,parents=True);q.write_bytes(payload);parts.append(part)
 m['datasets'][name]=dict(logical_records=len(rows),logical_sha256=hashlib.sha256(raw).hexdigest(),parts=parts);mp.write_text(json.dumps(m,ensure_ascii=False,indent=2)+'\n')
 live={v['path'] for d in m['datasets'].values() for v in d['parts']} | frozen_export_paths(base)
 for oldpart in old['parts']:
  if oldpart['path'] not in live:(base/oldpart['path']).unlink()

def partition_snapshot(max_bytes=4*1024*1024):
 manifest={'schema_version':'1.1.1','encoding':'UTF-8','record_format':'JSONL','transport_only':True,'partition_target_bytes':max_bytes,'datasets':{}}
 dest=TEMP/'partitions';dest.mkdir(exist_ok=True,parents=True)
 previous=dest/'manifest.json'
 if previous.exists():
  manifest['datasets']=json.loads(previous.read_bytes())['datasets']
 for p in sorted(TEMP.glob('*.jsonl')):
  if p.name in manifest['datasets'] or p.stat().st_size<=max_bytes:continue
  raw=p.read_bytes();lines=raw.splitlines(keepends=True);chunks=[];buf=[];size=0
  for line in lines:
   if buf and size+len(line)>max_bytes:chunks.append(b''.join(buf));buf=[];size=0
   buf.append(line);size+=len(line)
  if buf:chunks.append(b''.join(buf))
  parts=[]
  for i,b in enumerate(chunks):
   h=hashlib.sha256(b).hexdigest();q=p if i==0 else dest/p.stem/(h+'.jsonl')
   payload,part=partition_payload(p.name,str(q.relative_to(TEMP)),b,len(b.splitlines()),h)
   q.parent.mkdir(exist_ok=True,parents=True);q.write_bytes(payload);parts.append(part)
  manifest['datasets'][p.name]={'logical_records':len(lines),'logical_sha256':hashlib.sha256(raw).hexdigest(),'parts':parts}
 (dest/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
 return manifest
if __name__=='__main__':print(json.dumps(partition_snapshot(),ensure_ascii=False)[:1000])
