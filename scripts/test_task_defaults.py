"""Regression cases for lossless task storage and mixed legacy/sparse manifests."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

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
        with self.assertRaisesRegex(ValueError, 'Stored task partition differs'):
            unpack(self.data.replace(b'T1', b'T5', 1), self.part)
        with self.assertRaisesRegex(ValueError, 'no manifest binding'):
            unpack(self.data, {'path': 'tasks.jsonl'})


if __name__ == '__main__':
    unittest.main()
