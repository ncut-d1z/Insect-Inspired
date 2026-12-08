"""Lossless plaintext transport for task JSONL partitions."""
from collections import Counter
import hashlib
import json
import re

ENCODING = 'task-defaults-v1'
PREFIX = b'{"task_defaults_version":'
DEFAULTS = {
    'assessment_id': None,
    'cursor': None,
    'dependency_ids': [],
    'error_code': None,
    'failure_reason': None,
    'field_path': None,
    'normalized_parameters': {},
    'query_ids': [],
    'retry_at': None,
    'review_task_id': None,
    'source_id': None,
    'supporting_record_ids': [],
    'unknown_since_utc': None,
}
_STRING = rb'"(?:[^"\\]++|\\.)*+"'
_KEY = re.compile(rb'"([A-Za-z0-9_]+)":')
_ATOM = re.compile(rb'(?:' + _STRING + rb'|null|true|false|-?[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)(?=[,}])')
_NESTED = re.compile(_STRING + rb'|[{}\[\]]')
_LAYOUT = re.compile(rb'\{"_layout":([1-9][0-9]*),')


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def fields(line, start=1):
    """Return original key/value spans without changing any JSON literals."""
    if not line.startswith(b'{') or not line.endswith(b'}'):
        raise ValueError('Expected a compact task object')
    stop = len(line) - 1
    while start < stop:
        key = _KEY.match(line, start)
        if key is None:
            raise ValueError('Expected an unescaped compact task key')
        value_start = key.end()
        atom = _ATOM.match(line, value_start)
        if atom:
            end = atom.end()
        elif line[value_start:value_start+1] in (b'{', b'['):
            depth = 0
            for token in _NESTED.finditer(line, value_start):
                initial = line[token.start()]
                if initial in (ord('{'), ord('[')):
                    depth += 1
                elif initial in (ord('}'), ord(']')):
                    depth -= 1
                    if not depth:
                        end = token.end()
                        break
            else:
                raise ValueError('Unterminated nested task value')
        else:
            raise ValueError('Unsupported compact task value')
        yield key[1], line[start:end], line[value_start:end]
        if end == stop:
            return
        if line[end:end+1] != b',':
            raise ValueError('Invalid task field separator')
        start = end + 1
        if start == stop:
            raise ValueError('Trailing comma in task object')


def split_transport(raw):
    header, separator, body = raw.partition(b'\n')
    if not separator:
        raise ValueError('Missing task transport header')
    data = json.loads(header)
    if (type(data['task_defaults_version']) is not int or data['task_defaults_version'] != 1
            or compact(data['defaults']) != compact(DEFAULTS)):
        raise ValueError('Unknown task defaults or version')
    layouts = []
    literals = {k.encode(): compact(k) + b':' + compact(v) for k, v in DEFAULTS.items()}
    for layout in data['layouts']:
        keys = tuple(k.encode('ascii') for k in layout)
        if (not keys or any(not re.fullmatch(rb'[A-Za-z0-9_]+', k) for k in keys)
                or len(set(keys)) != len(keys) or b'_layout' in keys):
            raise ValueError('Invalid task field layout')
        layouts.append(tuple((k, literals.get(k)) for k in keys))
    if not layouts or len(set(layouts)) != len(layouts):
        raise ValueError('Missing or duplicate task layouts')
    return layouts, body


def restore_line(line, layouts):
    if not line.endswith(b'\n'):
        raise ValueError('Missing task linefeed')
    row = line[:-1]
    selector = _LAYOUT.match(row)
    index, start = (int(selector[1]), selector.end()) if selector else (0, 1)
    if index >= len(layouts):
        raise ValueError('Unknown task layout')
    source = iter(fields(row, start))
    item = next(source, None)
    output = []
    for key, default in layouts[index]:
        if item is not None and item[0] == key:
            output.append(item[1])
            item = next(source, None)
        elif default is not None:
            output.append(default)
        else:
            raise ValueError('Missing non-default task field')
    if item is not None:
        raise ValueError('Unexpected task field or order')
    return b'{' + b','.join(output) + b'}\n'


def unpack(raw, part, *, candidate=None):
    """Validate both byte bindings and return the original JSONL stream."""
    storage = part.get('storage')
    if storage:
        if storage['encoding'] != ENCODING or not raw.startswith(PREFIX):
            raise ValueError('Unsupported task partition encoding: ' + part['path'])
        if len(raw) != storage['bytes'] or digest(raw) != storage['sha256']:
            raise ValueError('Stored task partition differs: ' + part['path'])
        layouts, body = split_transport(raw)
        raw = b''.join(restore_line(row, layouts) for row in body.splitlines(keepends=True)
                       if candidate is None or candidate(row))
        if candidate is not None:
            return raw
    elif raw.startswith(PREFIX):
        raise ValueError('Task transport has no manifest binding: ' + part['path'])
    if 'sha256' in part and (len(raw) != part['bytes'] or digest(raw) != part['sha256']
                             or (raw.count(b'\n') != part['records'] and
                                 sum(bool(line.strip()) for line in raw.splitlines()) != part['records'])):
        raise ValueError('Logical partition differs: ' + part['path'])
    return raw


def encode_part(raw):
    """Use sparse transport when a compact legacy chunk can be encoded losslessly."""
    if not raw or not raw.endswith(b'\n'):
        return raw
    lines = raw.split(b'\n')[:-1]
    try:
        layouts = [tuple(key for key, _, _ in fields(line)) for line in lines]
    except (ValueError, IndexError):
        return raw
    frequency = Counter(layouts)
    ordered = [layout for layout, _ in frequency.most_common()]
    if any(not keys or len(set(keys)) != len(keys) or b'_layout' in keys for keys in ordered):
        return raw
    indices = {keys: i for i, keys in enumerate(ordered)}
    values = {k.encode(): compact(v) for k, v in DEFAULTS.items()}
    header = compact({'task_defaults_version': 1, 'defaults': DEFAULTS,
                      'layouts': [[k.decode('ascii') for k in keys] for keys in ordered]})
    rows = [header]
    for line, layout in zip(lines, layouts, strict=True):
        index = indices[layout]
        kept = [literal for key, literal, value in fields(line) if values.get(key) != value]
        if index:
            kept.insert(0, b'"_layout":' + str(index).encode())
        rows.append(b'{' + b','.join(kept) + b'}')
    packed = b'\n'.join(rows) + b'\n'
    return packed if len(packed) < len(raw) else raw


def pack(raw, part):
    stored = encode_part(raw)
    if stored == raw:
        return raw, part
    return stored, {**part, 'storage': {
        'encoding': ENCODING, 'bytes': len(stored), 'sha256': digest(stored),
    }}
