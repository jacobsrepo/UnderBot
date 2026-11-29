import io
import json
import unittest
from unittest.mock import patch
from ai_backend import chat, route, vision


class ChatTests(unittest.TestCase):
    def test_request_is_bounded_text_only(self):
        with patch('urllib.request.urlopen', return_value=io.BytesIO(b'{"message":{"content":"Hello"}}')) as call:
            self.assertEqual(chat('http://localhost:11435', 'qwen2.5:1.5b', 'Hi', 'demo'), 'Hello')
        request = call.call_args.args[0]
        body = json.loads(request.data)
        self.assertFalse(body['stream'])
        self.assertNotIn('tools', body)
        self.assertEqual(body['options']['num_predict'], 192)
        self.assertEqual(body['options']['num_ctx'], 4096)
        self.assertEqual(call.call_args.kwargs['timeout'], 150)

    def test_project_knowledge_is_supplied_as_context_not_tools(self):
        context = {'project_knowledge': {'available': True, 'format': 'text/turtle',
                                        'graph': 'ub:UnderBot schema:name "UnderBot" .'}}
        with patch('urllib.request.urlopen', return_value=io.BytesIO(b'{"message":{"content":"UnderBot"}}')) as call:
            chat('http://localhost', 'qwen', 'Tell me about the project', 'demo', context=context)
        body = json.loads(call.call_args.args[0].data)
        system = body['messages'][0]['content']
        self.assertIn('project_knowledge', system)
        self.assertIn('ub:UnderBot', system)
        self.assertNotIn('tools', body)

    def test_vision_request_contains_only_explicit_image_and_prompt(self):
        with patch('urllib.request.urlopen', return_value=io.BytesIO(b'{"message":{"content":"A robot arm"}}')) as call:
            answer = vision('http://localhost:11435', 'moondream:latest', 'What is visible?', b'jpeg')
        self.assertEqual(answer, 'A robot arm')
        body = json.loads(call.call_args.args[0].data)
        self.assertEqual(body['model'], 'moondream:latest')
        self.assertEqual(body['messages'][1]['content'], 'What is visible?')
        self.assertEqual(body['messages'][1]['images'], ['anBlZw=='])
        self.assertTrue(call.call_args.args[0].full_url.endswith('/api/chat'))
        self.assertNotIn('tools', body)
        self.assertEqual(body['options']['num_predict'], 32)

    def test_vision_rejects_missing_or_oversized_image(self):
        with self.assertRaises(ValueError):
            vision('http://localhost', 'moondream', 'Look', b'')
        with self.assertRaises(ValueError):
            vision('http://localhost', 'moondream', 'Look', b'x' * 2_000_001)

    def test_qwen_route_uses_bounded_json_schema(self):
        with patch('urllib.request.urlopen', return_value=io.BytesIO(b'{"message":{"content":"{\\"route\\":\\"vision\\"}"}}')) as call:
            self.assertEqual(route('http://localhost', 'qwen', 'What can you see?',
                                   history=[{'role': 'user', 'content': 'Use the camera'}]), 'vision')
        body = json.loads(call.call_args.args[0].data)
        self.assertEqual(body['format']['properties']['route']['enum'], ['text', 'vision'])
        self.assertEqual(body['options']['num_ctx'], 512)
        self.assertEqual(body['options']['num_predict'], 24)
        routed = json.loads(body['messages'][1]['content'])
        self.assertEqual(routed['recent_dialogue'][0]['content'], 'Use the camera')
    def test_empty_reply_fails(self):
        with patch('urllib.request.urlopen', return_value=io.BytesIO(b'{"message":{"content":""}}')):
            with self.assertRaises(ValueError):
                chat('http://localhost', 'qwen', 'Hi', 'demo')

    def test_oversized_reply_fails(self):
        with patch('urllib.request.urlopen', return_value=io.BytesIO(b'x' * 131073)):
            with self.assertRaises(ValueError):
                chat('http://localhost', 'qwen', 'Hi', 'demo')

    def test_connection_failure_propagates(self):
        with patch('urllib.request.urlopen', side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                chat('http://localhost', 'qwen', 'Hi', 'demo')
