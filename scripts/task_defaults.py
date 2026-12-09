"""Lossless sparse plaintext transport for canonical JSONL partitions."""
from collections import Counter
import hashlib
import json
import re

ENCODING = 'task-defaults-v1'
WORK_ENCODING = 'work-defaults-v1'
AUTHOR_ENCODING = 'author-defaults-v1'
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
WORK_DEFAULTS = {
    'abstract_items': [],
    'address': None,
    'authors': [],
    'degree_type': None,
    'discovery_path': [],
    'discovery_sources': [],
    'doi': None,
    'edition': None,
    'editors': [],
    'eid': None,
    'field_states': {},
    'identifiers': {},
    'institution': None,
    'isbn': None,
    'issn': None,
    'merge_history': [],
    'notes': '',
    'number': None,
    'pages': None,
    'publication_date': None,
    'publisher': None,
    'review_condition': '',
    'school': None,
    'seed_ids': [],
    'series': None,
    'title_variants': [],
    'u00_reasons': [],
    'url': None,
    'venue': None,
    'volume': None,
    'year': None,
}

AUTHOR_DEFAULTS = {
    'affiliation_history': [],
    'external_ids': {},
    'field_states': {},
    'name_variants': [],
    'orcid': None,
    'sources': [],
}

ADDITIONAL_DEFAULTS = {
    'aliases': {
        'historical_key': None,
    },
    'assessments': {
        'baseline': '',
        'baseline_records': [],
        'biological_implications': '',
        'cascade_event_id': None,
        'citation_roles': [],
        'condition_levels': [],
        'counter_evidence_types': [],
        'dataset_records': [],
        'degeneracy_conditions': [],
        'discard_reason': None,
        'effect': '',
        'engineering_implications': '',
        'excitation_requirements': [],
        'external_measurement_sources': [],
        'gauge_freedoms': [],
        'measurement_model': None,
        'metric_records': [],
        'observability_argument_locator': [],
        'observability_assumptions': [],
        'proof_record': None,
        'provenance_upload_ids': [],
        'rejection_codes': [],
        'scale_prior_details': [],
        'state_variables': [],
        'superseded_by_assessment_id': None,
    },
    'citation-edges': {
        'context_locators': [],
        'occurrence_ids': [],
    },
    'merged-work-audit': {
        'abstract_items': [],
        'eid': None,
        'merge_history': [],
        'number': None,
        'pages': None,
        'publisher': None,
        'seed_ids': [],
        'venue': None,
        'volume': None,
    },
    'organizations': {
        'external_ids': {},
        'historical_relations': [],
        'parent_org_id': None,
        'ror': None,
        'valid_from': None,
        'valid_to': None,
    },
    'project-relations': {
        'valid_from': None,
        'valid_to': None,
    },
    'queries': {
        'api_version': None,
        'count_after_dedup': None,
        'count_before_dedup': None,
        'cursor_in': None,
        'cursor_out': None,
        'error_code': None,
        'error_message': None,
        'field_states': {},
        'new_work_count': None,
        'new_work_ids': [],
        'queried_at_utc': None,
        'raw_parameters': {},
        'rerun_reason': None,
        'result_identifiers': [],
        'retry_at': None,
        'returned_count': None,
        'reused_query_id': None,
        'visible_total': None,
    },
    'reference-coverage': {
        'deposited_reference_count': None,
        'doi': None,
        'returned_reference_count': None,
    },
    'reference-occurrences': {
        'candidate_ids': [],
        'cited_work_id': None,
        'failure_reason': None,
        'field_states': {},
        'page': None,
        'reference_label': None,
    },
    'source-list-coverage': {
        'cursor': None,
        'distinct_count': None,
        'pending_version_relation_source_ids': [],
        'returned_count': None,
        'unresolved_source_ids': [],
        'visible_total': None,
    },
    'source-observations': {
        'http_status': None,
        'queried_at_utc': None,
        'returned_count': None,
        'source_result_identifiers': [],
        'source_search_query_count': None,
        'visible_total': None,
    },
    'uploads': {
        'discovery_path': [],
        'duplicate_of_upload_id': None,
        'field_states': {},
        'internal_batch_id': None,
    },
    'versions': {
        'field_states': {},
        'file_records': [],
        'identifiers': {},
        'related_version_ids': [],
        'version_date': None,
    },
}

FORMATS = {
    ENCODING: ('task_defaults_version', DEFAULTS),
    WORK_ENCODING: ('work_defaults_version', WORK_DEFAULTS),
    AUTHOR_ENCODING: ('author_defaults_version', AUTHOR_DEFAULTS),
    **{f'{name}-defaults-v1': (name.replace('-', '_') + '_defaults_version', defaults)
       for name, defaults in ADDITIONAL_DEFAULTS.items()},
}
DATASET_ENCODINGS = {
    'tasks': ENCODING,
    'works': WORK_ENCODING,
    'authors': AUTHOR_ENCODING,
    **{name: f'{name}-defaults-v1' for name in ADDITIONAL_DEFAULTS},
}
PREFIXES = {encoding: ('{"' + field + '":').encode()
            for encoding, (field, _) in FORMATS.items()}
TRANSPORT_PREFIXES = tuple(PREFIXES.values())
_STRING = rb'"(?:[^"\\]++|\\.)*+"'
_KEY = re.compile(rb'"([A-Za-z0-9_]+)":')
_ATOM = re.compile(rb'(?:' + _STRING + rb'|null|true|false|-?[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)(?=[,}])')
_NESTED = re.compile(_STRING + rb'|[{}\[\]]')
_LAYOUT = re.compile(rb'\{"_layout":([1-9][0-9]*)(?:,|(?=}))')


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def fields(line, start=1):
    """Return original key/value spans without changing any JSON literals."""
    if not line.startswith(b'{') or not line.endswith(b'}'):
        raise ValueError('Expected a compact JSONL object')
    stop = len(line) - 1
    while start < stop:
        key = _KEY.match(line, start)
        if key is None:
            raise ValueError('Expected an unescaped compact JSONL key')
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
                raise ValueError('Unterminated nested JSONL value')
        else:
            raise ValueError('Unsupported compact JSONL value')
        yield key[1], line[start:end], line[value_start:end]
        if end == stop:
            return
        if line[end:end+1] != b',':
            raise ValueError('Invalid JSONL field separator')
        start = end + 1
        if start == stop:
            raise ValueError('Trailing comma in JSONL object')


def split_transport(raw, encoding):
    version_field, defaults = FORMATS[encoding]
    header, separator, body = raw.partition(b'\n')
    if not separator:
        raise ValueError('Missing sparse JSONL header')
    data = json.loads(header)
    if (type(data[version_field]) is not int or data[version_field] != 1
            or compact(data['defaults']) != compact(defaults)):
        raise ValueError('Unknown sparse JSONL defaults or version')
    layouts = []
    literals = {k.encode(): compact(k) + b':' + compact(v) for k, v in defaults.items()}
    for layout in data['layouts']:
        keys = tuple(k.encode('ascii') for k in layout)
        if (not keys or any(not re.fullmatch(rb'[A-Za-z0-9_]+', k) for k in keys)
                or len(set(keys)) != len(keys) or b'_layout' in keys):
            raise ValueError('Invalid sparse JSONL field layout')
        layouts.append(tuple((k, literals.get(k)) for k in keys))
    if not layouts or len(set(layouts)) != len(layouts):
        raise ValueError('Missing or duplicate sparse JSONL layouts')
    return layouts, body


def restore_line(line, layouts):
    if not line.endswith(b'\n'):
        raise ValueError('Missing sparse JSONL linefeed')
    row = line[:-1]
    selector = _LAYOUT.match(row)
    index, start = (int(selector[1]), selector.end()) if selector else (0, 1)
    if index >= len(layouts):
        raise ValueError('Unknown sparse JSONL layout')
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
            raise ValueError('Missing non-default JSONL field')
    if item is not None:
        raise ValueError('Unexpected JSONL field or order')
    return b'{' + b','.join(output) + b'}\n'


def restore_transport(raw, encoding, *, candidate=None):
    if not raw.startswith(PREFIXES[encoding]):
        raise ValueError('Sparse JSONL header differs from the declared encoding')
    layouts, body = split_transport(raw, encoding)
    return b''.join(restore_line(row, layouts) for row in body.splitlines(keepends=True)
                    if candidate is None or candidate(row))


def restore_archived(raw):
    """Restore a frozen input whose original byte digest is bound separately."""
    for encoding, prefix in PREFIXES.items():
        if raw.startswith(prefix):
            return restore_transport(raw, encoding)
    return raw


def unpack(raw, part, *, candidate=None):
    """Validate both byte bindings and return the original JSONL stream."""
    storage = part.get('storage')
    if storage:
        encoding = storage['encoding']
        if encoding not in FORMATS:
            raise ValueError('Unsupported partition encoding: ' + part['path'])
        if len(raw) != storage['bytes'] or digest(raw) != storage['sha256']:
            raise ValueError('Stored partition differs: ' + part['path'])
        raw = restore_transport(raw, encoding, candidate=candidate)
        if candidate is not None:
            return raw
    elif raw.startswith(TRANSPORT_PREFIXES):
        raise ValueError('Sparse JSONL transport has no manifest binding: ' + part['path'])
    if 'sha256' in part and (len(raw) != part['bytes'] or digest(raw) != part['sha256']
                             or (raw.count(b'\n') != part['records'] and
                                 sum(bool(line.strip()) for line in raw.splitlines()) != part['records'])):
        raise ValueError('Logical partition differs: ' + part['path'])
    return raw


def encode_part(raw, encoding=ENCODING):
    """Use sparse transport when a compact legacy chunk can be encoded losslessly."""
    version_field, defaults = FORMATS[encoding]
    if not raw or not raw.endswith(b'\n'):
        return raw
    lines = raw.split(b'\n')[:-1]
    try:
        layouts = [tuple(key for key, _, _ in fields(line)) for line in lines]
    except (ValueError, IndexError):
        return raw
    frequency = Counter(layouts)
    if encoding in (ENCODING, WORK_ENCODING, AUTHOR_ENCODING):
        ordered = [layout for layout, _ in frequency.most_common()]
    else:
        ordered = list(frequency)
        primary = max(range(len(ordered)), key=lambda i: frequency[ordered[i]])
        ordered[0], ordered[primary] = ordered[primary], ordered[0]
    if any(not keys or len(set(keys)) != len(keys) or b'_layout' in keys for keys in ordered):
        return raw
    indices = {keys: i for i, keys in enumerate(ordered)}
    values = {k.encode(): compact(v) for k, v in defaults.items()}
    header = compact({version_field: 1, 'defaults': defaults,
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


def pack(raw, part, encoding=ENCODING):
    stored = encode_part(raw, encoding)
    if stored == raw:
        return raw, part
    return stored, {**part, 'storage': {
        'encoding': encoding, 'bytes': len(stored), 'sha256': digest(stored),
    }}
