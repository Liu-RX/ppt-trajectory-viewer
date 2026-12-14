import json
from pathlib import Path
import tempfile
import unittest

import jsonl_index
from server import create_app


DEMO = Path(__file__).resolve().parents[1] / 'examples' / 'demo'


class ServerTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.state = Path(folder.name)
        self.previous_cache = jsonl_index.CACHE_DIR
        jsonl_index.CACHE_DIR = self.state / 'indexes'
        self.addCleanup(setattr, jsonl_index, 'CACHE_DIR', self.previous_cache)
        self.client = create_app(DEMO, self.state).test_client()

    def test_edit_decks_and_trajectory_link(self):
        response = self.client.get('/api/ppt/records?type=edit')
        self.assertEqual(response.status_code, 200)
        case, = response.json['records']
        self.assertEqual([a['role'] for a in case['artifacts']], ['before', 'template', 'after'])
        self.assertNotIn('_file', case['artifacts'][0])
        trace = self.client.get('/api/ppt/trajectory/sample-edit')
        self.assertEqual(trace.json['data']['messages'][0]['content'], case['query'])
        preview = self.client.get('/api/ppt/preview/sample-edit/2')
        self.assertEqual(preview.json, {'status': 'ready', 'pages': [1, 2]})
        with self.client.get('/api/ppt/slide/sample-edit/2/2') as slide:
            self.assertEqual(slide.mimetype, 'image/png')
            self.assertTrue(slide.data.startswith(b'\x89PNG'))
        with self.client.get('/api/ppt/artifact/sample-edit/2') as deck:
            self.assertTrue(deck.data.startswith(b'PK'))
            self.assertIn('attachment', deck.headers['Content-Disposition'])

    def test_dataset_paths_and_revision_bound_annotations(self):
        for query in ('folder=..&file=trajectories.jsonl', 'file=../trajectories.jsonl', 'file=cases.json'):
            self.assertIn(self.client.get('/api/line?' + query).status_code, {400, 403, 404})
        foreign = self.client.get('/api/ppt/records', headers={'Host': 'another.example'})
        self.assertEqual(foreign.status_code, 400)
        endpoint = '/api/ppt/annotation/sample-edit'
        note = dict(reviewer='Synthetic reviewer', verdict='pass', problem='', revision=0)
        saved = self.client.put(endpoint, json=note)
        self.assertEqual(saved.json['annotation']['revision'], 1)
        self.assertEqual(self.client.put(endpoint, json=note).status_code, 409)
        self.assertEqual(self.client.get(endpoint).json['annotation']['verdict'], 'pass')

    def test_modified_case_source_is_flagged(self):
        root = self.state / 'data'
        root.mkdir()
        (root / 'trace.jsonl').write_text('{"messages":[]}\n', encoding='utf-8')
        manifest = [dict(id='case-1', type='generation', source='trace.jsonl', line=1,
                         query='Synthetic query', row_sha256='0' * 64)]
        (root / 'cases.json').write_text(json.dumps(manifest), encoding='utf-8')
        client = create_app(root, self.state).test_client()
        self.assertEqual(client.get('/api/ppt/trajectory/case-1').status_code, 409)


if __name__ == '__main__':
    unittest.main()
