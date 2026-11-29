"""Generate partitioned research views while bounding the resident source records."""
from collections import Counter
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from jsonschema import Draft202012Validator, FormatChecker

from export_run import (EDGE_FIELDS, NODE_FIELDS, POINTER_SCHEMA, bibliography,
                        finish_export, person_affiliations, research_paths,
                        work_authorships, write_json)
from partitioned_research_json import CollectionSchema, ENTITY_KEYS, GRAPH_KEYS, encode, view_files, write_view
from storage import iter_logical


class OrderedCollections:
    """The private database only sorts derived rows. Canonical JSONL is never modified."""

    def __init__(self, db):
        self.db = db
        self.counts = Counter()
        db.execute("PRAGMA cache_size=-16384")
        db.execute("PRAGMA journal_mode=OFF")
        db.execute("CREATE TABLE rows (collection TEXT, id TEXT, body BLOB, "
                   "PRIMARY KEY (collection, id))")

    def add(self, name, identity, body):
        self.db.execute("INSERT INTO rows VALUES (?,?,?)", (name, identity, body))
        self.counts[name] += 1

    def put(self, name, row):
        keys = ENTITY_KEYS if name in ENTITY_KEYS else GRAPH_KEYS
        self.add(name, row[keys[name]], encode(row))

    def bodies(self, name):
        for body, in self.db.execute("SELECT body FROM rows WHERE collection=? ORDER BY id", (name,)):
            yield body


def validated_partition(entry, name, keys, prefix, registry, ordered):
    validator = Draft202012Validator({'$schema': registry['$schema'], '$ref': '#/$defs/' + name,
                                      '$defs': registry['$defs']}, format_checker=FormatChecker())
    checked = CollectionSchema(registry['$defs'][name], validator, prefix, keys)
    view = {**prefix, **{key: checked.rows(key, map(json.loads, ordered.bodies(key))) for key in keys}}
    write_view(entry, view, keys)
    return view_files(entry)


def run_partitioned(args, registry, scope):
    output = args.output_dir
    output.mkdir(parents=True, exist_ok=True)
    prefix = dict(scope_id=scope['scope_id'], checkpoint_id=args.checkpoint,
                  schema_version=registry['schema_version'])
    counts = Counter()

    def source(filename):
        counts[filename] = 0
        for row in iter_logical(filename, base=args.repo / 'temp'):
            counts[filename] += 1
            yield row

    active = sorted((a for a in source('assessments.jsonl') if a['assessment_status'] == 'active'),
                    key=lambda a: a['assessment_id'])
    assessed = {a['work_id'] for a in active}
    discoveries = [d for d in source('discovery-paths.jsonl') if d['work_id'] in assessed]
    path_ids = {step.get(key) for d in discoveries for step in d.get('steps', [])
                for key in ('from_entity_id', 'to_entity_id')}
    seeds = {s['seed_id']: s for s in source('seed-manifest.jsonl') if s.get('record_type') == 'seed_mapping'}
    authored_status = Counter()
    path_edges, path_relations = [], []
    key_to_id, confidence = {}, {}
    patch_needed = registry['$defs']['citation_graph']['properties']['unresolved_occurrences']['items'] != POINTER_SCHEMA
    registry['$defs']['citation_graph']['properties']['unresolved_occurrences']['items'] = POINTER_SCHEMA
    artifacts = []
    with TemporaryDirectory(prefix='ordered-views-', dir=output) as tmp, closing(
            sqlite3.connect(Path(tmp) / 'collections.db')) as db:
        ordered = OrderedCollections(db)

        def add_relation(row):
            ordered.put('relations', row)
            if row['relation_type'] == 'authored_by':
                authored_status[row['verification_status']] += 1
            if row['from_id'] in path_ids and (row['to_id'] in path_ids or row['relation_type'] == 'authored_by'):
                path_relations.append(row)

        for p in source('authors.jsonl'):
            confidence[p['person_id']] = p.get('identity_confidence')
            ordered.put('people', p)
            for relation in person_affiliations(p):
                add_relation(relation)
        for w in source('works.jsonl'):
            wid, key = w['work_id'], w['work_key']
            key_to_id[key] = wid
            ordered.add('bibliography', key, bibliography({wid: w}, scope).encode('utf-8'))
            ordered.put('work_refs', {'work_id': wid, 'work_key': key})
            ordered.put('nodes', {k: w[k] for k in NODE_FIELDS})
            for relation in work_authorships(w, confidence):
                add_relation(relation)
        del confidence
        for r in source('project-relations.jsonl'):
            add_relation(r)
        for collection in ('organizations', 'projects'):
            for row in source(collection + '.jsonl'):
                ordered.put(collection, row)
        for e in source('citation-edges.jsonl'):
            if not e.get('occurrence_ids') and not e.get('discovery_sources'):
                raise ValueError('Missing discovery evidence for ' + e['edge_id'])
            edge = {**{k: e[k] for k in EDGE_FIELDS}, 'citing_work_id': key_to_id[e['citing_key']],
                    'cited_work_id': key_to_id[e['cited_key']]}
            ordered.put('edges', edge)
            if edge['citing_work_id'] in path_ids and edge['cited_work_id'] in path_ids:
                path_edges.append(edge)
        for r in source('reference-occurrences.jsonl'):
            if r.get('cited_work_id') is None:
                pointer = {k: r.get(k) for k in ('occurrence_id', 'citing_work_id', 'candidate_ids', 'failure_reason')}
                ordered.put('unresolved_occurrences', {**pointer, 'canonical_dataset': 'temp/reference-occurrences.jsonl'})
        for a in active:
            if 'independent_progress' in a['relation_type']:
                ordered.put('independent_progress', {k: a[k] for k in ('assessment_id','work_id','limitation_id','relation_type')})
        db.commit()
        bib = output / 'ref.bib'
        with bib.open('wb') as dest:
            for pos, entry in enumerate(ordered.bodies('bibliography')):
                if pos:
                    dest.write(b'\n')
                dest.write(entry)
        artifacts.append(bib)
        for name, keys in [('citation_graph', GRAPH_KEYS), ('research_entities', ENTITY_KEYS)]:
            artifacts.extend(validated_partition(output / 'temp/exports' / (name + '.json'), name, keys,
                                                 prefix, registry, ordered))
        totals = ordered.counts
    paths = {**prefix, 'paths': research_paths(active, {}, seeds, discoveries, sorted(path_edges, key=lambda e:e['edge_id']),
                                               sorted(path_relations, key=lambda r:r['relation_id']))}
    Draft202012Validator({'$schema': registry['$schema'], '$ref': '#/$defs/research_paths',
                          '$defs': registry['$defs']}, format_checker=FormatChecker()).validate(paths)
    path = output / 'temp/exports/research_paths.json'
    write_json(path, paths)
    artifacts.append(path)
    metrics = dict(bibtex_entries=totals['bibliography'], graph_nodes=totals['nodes'], graph_edges=totals['edges'],
                   unresolved_pointers=totals['unresolved_occurrences'], independent_progress=totals['independent_progress'],
                   active_assessments=len(active), entity_relations=totals['relations'], paths=len(paths['paths']),
                   path_gaps=sum(bool(p['gap_reason']) for p in paths['paths']))
    finish_export(args, prefix, active, counts, metrics, dict(authored_status), patch_needed, artifacts)
