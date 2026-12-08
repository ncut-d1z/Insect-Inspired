"""Snapshot JSONL partition transport. Records and IDs do not change."""
from pathlib import Path
import json,hashlib,re
REPO=Path(__file__).resolve().parents[1];TEMP=REPO/'temp'
def logical_paths(name,base=TEMP):
 path=Path(base)/name
 manifest=Path(base)/'partitions/manifest.json'
 if manifest.exists():
  datasets=json.loads(manifest.read_bytes())['datasets']
  if name in datasets:return [Path(base)/x['path'] for x in datasets[name]['parts']]
 return [path]

def iter_logical(name,base=TEMP,*,decode=json.loads):
 for p in logical_paths(name,base):
  with p.open(encoding="utf-8") as f:
   for line in f:
    if line.strip():yield decode(line)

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


def row_predicate(name, matching):
    fields = _PREFIX_FIELDS[name]
    if not matching.keys() <= set(fields):
        raise ValueError('Unindexed selection fields for '+name)
    pattern = _PREFIXES[name]
    wanted = [(fields.index(field)+1,{s.encode('utf8') for s in values}) for field,values in matching.items()]
    def select(raw):
        match = pattern.match(raw)
        if match and not any(match[group] in values for group,values in wanted):
            return None
        parsed = json.loads(raw)
        return parsed if any(parsed.get(field) in values for field,values in matching.items()) else None
    return select


def matching_logical(name, matching, base=TEMP):
    if not any(matching.values()):return
    select = row_predicate(name, matching)
    for path in logical_paths(name,base):
        with path.open('rb') as source:
            for raw in source:
                if raw.isspace():continue
                row = select(raw)
                if row is not None:yield row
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
  h=hashlib.sha256(b).hexdigest();q=p if i==0 else base/'partitions'/p.stem/(h+'.jsonl');q.parent.mkdir(exist_ok=True,parents=True);q.write_bytes(b);parts.append(dict(path=str(q.relative_to(base)),sha256=h,records=len(b.splitlines()),bytes=len(b)))
 m['datasets'][name]=dict(logical_records=len(rows),logical_sha256=hashlib.sha256(raw).hexdigest(),parts=parts);mp.write_text(json.dumps(m,ensure_ascii=False,indent=2)+'\n')
 live={v['path'] for d in m['datasets'].values() for v in d['parts']}
 for oldpart in old['parts']:
  if oldpart['path'] not in live:(base/oldpart['path']).unlink()

def partition_snapshot(max_bytes=4*1024*1024):
 manifest={'schema_version':'1.1.1','encoding':'UTF-8','record_format':'JSONL','transport_only':True,'partition_target_bytes':max_bytes,'datasets':{}}
 dest=TEMP/'partitions';dest.mkdir(exist_ok=True)
 for p in sorted(TEMP.glob('*.jsonl')):
  if p.stat().st_size<=max_bytes:continue
  raw=p.read_bytes();lines=raw.splitlines(keepends=True);chunks=[];buf=[];size=0
  for line in lines:
   if buf and size+len(line)>max_bytes:chunks.append(b''.join(buf));buf=[];size=0
   buf.append(line);size+=len(line)
  if buf:chunks.append(b''.join(buf))
  parts=[]
  for i,b in enumerate(chunks):
   h=hashlib.sha256(b).hexdigest();q=p if i==0 else dest/p.stem/(h+'.jsonl');q.parent.mkdir(parents=True,exist_ok=True);q.write_bytes(b)
   parts.append({'path':str(q.relative_to(TEMP)),'sha256':h,'records':len(b.splitlines()),'bytes':len(b)})
  manifest['datasets'][p.name]={'logical_records':len(lines),'logical_sha256':hashlib.sha256(raw).hexdigest(),'parts':parts}
 (dest/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
 return manifest
if __name__=='__main__':print(json.dumps(partition_snapshot(),ensure_ascii=False)[:1000])
