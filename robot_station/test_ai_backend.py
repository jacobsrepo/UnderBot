import io
import json
import unittest
from unittest.mock import patch

from ai_backend import chat, completion_url, route, vision


def completion(content, finish_reason="stop"):
    return io.BytesIO(
        json.dumps(
            {
                "choices": [
                    {
                        "finish_reason": finish_reason,
                        "message": {"role": "assistant", "content": content},
                    }
                ]
            }
        ).encode()
    )


class ChatTests(unittest.TestCase):
    def test_completion_url_accepts_server_v1_or_full_endpoint(self):
        expected = "http://localhost:1234/v1/chat/completions"
        self.assertEqual(completion_url("http://localhost:1234"), expected)
        self.assertEqual(completion_url("http://localhost:1234/v1"), expected)
        self.assertEqual(completion_url(expected), expected)

    def test_request_is_bounded_text_only(self):
        with patch(
            "urllib.request.urlopen", return_value=completion("Hello")
        ) as call:
            self.assertEqual(
                chat("http://localhost:1234/v1", "qwen/qwen3.5-9b", "Hi", "demo"),
                "Hello",
            )
        request = call.call_args.args[0]
        body = json.loads(request.data)
        self.assertTrue(request.full_url.endswith("/v1/chat/completions"))
        self.assertFalse(body["stream"])
        self.assertNotIn("tools", body)
        self.assertEqual(body["max_tokens"], 192)
        self.assertEqual(body["reasoning_effort"], "none")
        self.assertEqual(call.call_args.kwargs["timeout"], 150)

    def test_project_knowledge_is_supplied_as_context_not_tools(self):
        context = {
            "project_knowledge": {
                "available": True,
                "format": "text/turtle",
                "graph": 'ub:UnderBot schema:name "UnderBot" .',
            }
        }
        with patch(
            "urllib.request.urlopen", return_value=completion("UnderBot")
        ) as call:
            chat(
                "http://localhost:1234",
                "qwen/qwen3.5-9b",
                "Tell me about the project",
                "demo",
                context=context,
            )
        body = json.loads(call.call_args.args[0].data)
        system = body["messages"][0]["content"]
        self.assertIn("project_knowledge", system)
        self.assertIn("ub:UnderBot", system)
        self.assertNotIn("tools", body)

    def test_vision_request_contains_only_explicit_image_and_prompt(self):
        with patch(
            "urllib.request.urlopen", return_value=completion("A robot arm")
        ) as call:
            answer = vision(
                "http://localhost:1234",
                "qwen/qwen3.5-9b",
                "What is visible?",
                b"jpeg",
            )
        self.assertEqual(answer, "A robot arm")
        body = json.loads(call.call_args.args[0].data)
        self.assertEqual(body["model"], "qwen/qwen3.5-9b")
        content = body["messages"][1]["content"]
        self.assertEqual(content[0], {"type": "text", "text": "What is visible?"})
        self.assertEqual(
            content[1],
            {
                "type": "image_url",
                "image_url": {"url": "data:image/jpeg;base64,anBlZw=="},
            },
        )
        self.assertNotIn("tools", body)
        self.assertEqual(body["max_tokens"], 48)

    def test_vision_rejects_missing_or_oversized_image(self):
        with self.assertRaises(ValueError):
            vision("http://localhost", "qwen", "Look", b"")
        with self.assertRaises(ValueError):
            vision("http://localhost", "qwen", "Look", b"x" * 2_000_001)

    def test_qwen_route_uses_bounded_json_schema(self):
        with patch(
            "urllib.request.urlopen",
            return_value=completion('{"route":"vision"}'),
        ) as call:
            self.assertEqual(
                route(
                    "http://localhost:1234",
                    "qwen/qwen3.5-9b",
                    "What can you see?",
                    history=[{"role": "user", "content": "Use the camera"}],
                ),
                "vision",
            )
        body = json.loads(call.call_args.args[0].data)
        schema = body["response_format"]["json_schema"]
        self.assertTrue(schema["strict"])
        self.assertEqual(
            schema["schema"]["properties"]["route"]["enum"], ["text", "vision"]
        )
        self.assertEqual(body["max_tokens"], 24)
        routed = json.loads(body["messages"][1]["content"])
        self.assertEqual(routed["recent_dialogue"][0]["content"], "Use the camera")

    def test_incomplete_structured_reply_fails(self):
        with patch(
            "urllib.request.urlopen",
            return_value=completion('{"route":"text"}', finish_reason="length"),
        ):
            with self.assertRaises(ValueError):
                route("http://localhost", "qwen", "Hello")

    def test_empty_reply_fails(self):
        with patch("urllib.request.urlopen", return_value=completion("")):
            with self.assertRaises(ValueError):
                chat("http://localhost", "qwen", "Hi", "demo")

    def test_oversized_reply_fails(self):
        with patch("urllib.request.urlopen", return_value=io.BytesIO(b"x" * 131073)):
            with self.assertRaises(ValueError):
                chat("http://localhost", "qwen", "Hi", "demo")

    def test_connection_failure_propagates(self):
        with patch("urllib.request.urlopen", side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                chat("http://localhost", "qwen", "Hi", "demo")


if __name__ == "__main__":
    unittest.main()
