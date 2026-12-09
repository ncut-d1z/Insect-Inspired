"""Regression cases for lossless task storage and mixed legacy/sparse manifests."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from storage import iter_logical, matching_logical, partition_payload
from task_defaults import digest, unpack


class TaskDefaultsTest(unittest.TestCase):
    def setUp(self):
        escaped = rb'{"task_id":"T1","entity_type":"work","entity_id":"W1","cursor":null,"normalized_parameters":{},"query_ids":[],"supporting_record_ids":[],"review_condition":"\u00e9"}'
        absent = b'{"task_id":"T2","entity_type":"work","entity_id":"W2","review_condition":"older"}'
        reordered = b'{"query_ids":["Q1"],"entity_type":"work","entity_id":"W3","task_id":"T3","cursor":""}'
        self.raw = b'\n'.join([escaped] * 24 + [absent, reordered]) + b'\n'
        self.data, self.part = partition_payload('tasks', 'tasks.jsonl', self.raw, 26)
        self.assertIn('storage', self.part)

    def test_roundtrip_retains_missing_fields_and_literal_bytes(self):
        self.assertEqual(unpack(self.data, self.part), self.raw)
        self.assertNotEqual(digest(self.data), self.part['sha256'])
        restored = [json.loads(row) for row in unpack(self.data, self.part).splitlines()]
        self.assertEqual(restored[0]['query_ids'], [])
        self.assertIsNone(restored[0]['cursor'])
        self.assertNotIn('cursor', restored[-2])
        self.assertNotIn('supporting_record_ids', restored[-2])
        self.assertEqual(restored[-1]['cursor'], '')

    def test_mixed_manifest_keeps_logical_lookup(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / 'partitions').mkdir()
            (base / self.part['path']).write_bytes(self.data)
            legacy = b'{"task_id":"T4","entity_type":"work","entity_id":"W4"}\n'
            (base / 'legacy.jsonl').write_bytes(legacy)
            manifest = {'datasets': {'tasks.jsonl': {'parts': [self.part, {'path': 'legacy.jsonl'}]}}}
            (base / 'partitions/manifest.json').write_text(json.dumps(manifest), encoding='utf8')
            self.assertEqual(list(iter_logical('tasks.jsonl', base)),
                             [json.loads(row) for row in (self.raw + legacy).splitlines()])
            selected = list(matching_logical('tasks.jsonl', {'task_id': {'T2', 'T3', 'T4'}}, base))
            self.assertEqual([r['task_id'] for r in selected], ['T2', 'T3', 'T4'])

    def test_does_not_accept_wrong_physical_binding(self):
        with self.assertRaisesRegex(ValueError, 'Stored partition differs'):
            unpack(self.data.replace(b'T1', b'T5', 1), self.part)
        with self.assertRaisesRegex(ValueError, 'no manifest binding'):
            unpack(self.data, {'path': 'tasks.jsonl'})


class WorkDefaultsTest(unittest.TestCase):
    def test_explicit_blank_and_missing_work_values_are_distinct(self):
        full = b'{"work_id":"W1","pages":null,"field_states":{},"merge_history":[],"notes":""}'
        missing = b'{"work_id":"W2"}'
        present = b'{"pages":"1-4","work_id":"W3","merge_history":[{"id":"M"}],"notes":"a"}'
        raw = b'\n'.join([full] * 40 + [missing, present]) + b'\n'
        stored, part = partition_payload('works', 'works.jsonl', raw, 42)
        self.assertEqual(part['storage']['encoding'], 'work-defaults-v1')
        self.assertLess(len(stored), len(raw))
        self.assertEqual(unpack(stored, part), raw)
        restored = [json.loads(row) for row in unpack(stored, part).splitlines()]
        self.assertNotIn('pages', restored[-2])
        self.assertIsNone(restored[0]['pages'])
        self.assertEqual(restored[0]['notes'], '')
        self.assertEqual(restored[-1]['pages'], '1-4')

        from rebuild_research_exports import restore_inputs

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / 'shard.jsonl'
            source.write_bytes(stored)
            sha = digest(raw)
            catalog = {sha: {'path': 'shard.jsonl', 'bytes': len(raw)}}
            with patch('rebuild_research_exports.ROOT', root):
                restore_inputs(root / 'input', catalog, {'temp/works.jsonl': sha})
            self.assertEqual((root / 'input/temp/works.jsonl').read_bytes(), raw)

    def test_keeps_legacy_encoding_when_sparse_would_grow(self):
        raw = b'{"work_id":"W1","pages":null}\n'
        stored, part = partition_payload('works', 'works.jsonl', raw, 1)
        self.assertEqual(stored, raw)
        self.assertNotIn('storage', part)


class AuthorDefaultsTest(unittest.TestCase):
    def test_explicit_null_and_missing_author_values_are_distinct(self):
        full = b'{"person_id":"P1","orcid":null,"field_states":{},"affiliation_history":[],"external_ids":{}}'
        missing = b'{"person_id":"P2"}'
        present = b'{"orcid":"0000-0000-0000-0001","person_id":"P3","affiliation_history":[{"id":"O1"}]}'
        raw = b'\n'.join([full] * 40 + [missing, present]) + b'\n'
        stored, part = partition_payload('authors', 'authors.jsonl', raw, 42)
        self.assertEqual(part['storage']['encoding'], 'author-defaults-v1')
        self.assertEqual(unpack(stored, part), raw)
        restored = [json.loads(row) for row in unpack(stored, part).splitlines()]
        self.assertIsNone(restored[0]['orcid'])
        self.assertNotIn('orcid', restored[-2])
        self.assertEqual(restored[0]['affiliation_history'], [])
        self.assertNotIn('affiliation_history', restored[-2])
        self.assertEqual(restored[0]['external_ids'], {})
        self.assertNotIn('external_ids', restored[-2])
        self.assertEqual(restored[-1]['affiliation_history'], [{'id': 'O1'}])


class AdditionalDefaultsTest(unittest.TestCase):
    def test_sparse_audit_keeps_logical_offsets_and_missing_values(self):
        from audit_run11_checkpoint import LogicalRows

        full = b'{"version_id":"V1","field_states":{},"file_records":[],"version_date":null}'
        missing = b'{"version_id":"V2"}'
        raw = b'\n'.join([full] * 40 + [missing]) + b'\n'
        stored, part = partition_payload('versions', 'versions.jsonl', raw, 41)
        self.assertEqual(part['storage']['encoding'], 'versions-defaults-v1')
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / part['path']).write_bytes(stored)
            rows = LogicalRows(base, 'versions.jsonl', [part])
            try:
                offsets = [(rows.position, row) for row in rows]
                for offset, row in reversed(offsets):
                    self.assertEqual(rows.read_at(offset), row)
                self.assertIsNone(offsets[0][1]['version_date'])
                self.assertNotIn('version_date', offsets[-1][1])
                self.assertNotIn('field_states', offsets[-1][1])
            finally:
                rows.close()


if __name__ == '__main__':
    unittest.main()
