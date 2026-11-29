import tempfile
import unittest
from pathlib import Path

from project_knowledge import knowledge_snapshot


class ProjectKnowledgeTests(unittest.TestCase):
    def test_default_graph_contains_current_project_resources(self):
        result = knowledge_snapshot()
        self.assertTrue(result['available'])
        self.assertEqual(result['format'], 'text/turtle')
        self.assertIn('ub:UnderBot', result['graph'])
        self.assertIn('Underbot-Website', result['graph'])
        self.assertIn('production website URL is not recorded', result['graph'])

    def test_missing_graph_is_explicit(self):
        result = knowledge_snapshot('definitely-missing-underbot-ontology.ttl')
        self.assertEqual(result, {'available': False, 'error_code': 'not_found'})

    def test_oversized_graph_is_not_loaded(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'large.ttl'
            path.write_text('x' * 20, encoding='utf-8')
            self.assertEqual(knowledge_snapshot(path, max_bytes=10),
                             {'available': False, 'error_code': 'too_large'})


if __name__ == '__main__':
    unittest.main()
