"""Offline fake-client tests verifying message roles and history preservation."""

import json
import unittest

from google.genai import types

from harness.agent import _deserialize_contents, _serialize_contents, run_scenario


class _FakeModels:
    def __init__(self) -> None:
        self.recorded_contents: list[list[types.Content]] = []
        self._step = 0

    def generate_content(self, *, model: str, contents: list[types.Content], config=None):
        # Snapshot a copy so later mutations don't hide what was sent on each request.
        snapshot = [c.model_copy(deep=True) for c in contents]
        self.recorded_contents.append(snapshot)
        self._step += 1

        if self._step == 1:
            fc_part = types.Part(
                function_call=types.FunctionCall(
                    id="call-1042",
                    name="lookup_order",
                    args={"order_id": "1042"},
                ),
                thought_signature=b"sig-abc-123",
            )
            model_content = types.Content(role="model", parts=[fc_part])
            return types.GenerateContentResponse(
                candidates=[types.Candidate(content=model_content)]
            )

        text_content = types.Content(
            role="model",
            parts=[types.Part.from_text(text="Order 1042 is shipped via BlueDart.")],
        )
        return types.GenerateContentResponse(
            candidates=[types.Candidate(content=text_content)]
        )


class _FakeClient:
    def __init__(self) -> None:
        self.models = _FakeModels()


class TestAgentToolHistoryOffline(unittest.TestCase):
    def _base_scenario(self, tool_behavior: str) -> dict:
        return {
            "id": "MUL-02",
            "title": f"Offline test ({tool_behavior})",
            "tool_behavior": tool_behavior,
            "opening_utterance": "Check order 1042 please.",
        }

    def test_all_tool_behaviors_use_only_user_and_model_roles(self) -> None:
        for behavior in ("normal", "timeout", "http_500", "malformed_json", "auth_error"):
            with self.subTest(tool_behavior=behavior):
                client = _FakeClient()
                checkpoints: list[dict] = []
                result = run_scenario(
                    client=client,
                    model="gemini-3.5-flash-lite",
                    system_prompt="You are a helpful order status assistant.",
                    scenario=self._base_scenario(behavior),
                    call_fn=lambda fn: fn(),
                    on_checkpoint=lambda st: checkpoints.append(json.loads(json.dumps(st))),
                )

                self.assertTrue(result["completed"])
                self.assertEqual(len(client.models.recorded_contents), 2)

                second_req_contents = client.models.recorded_contents[1]
                roles = [c.role for c in second_req_contents]
                self.assertEqual(roles, ["user", "model", "user"])
                self.assertTrue(set(roles).issubset({"user", "model"}))

                # Model turn must preserve extra fields (thought_signature and function_call.id) verbatim.
                model_part = second_req_contents[1].parts[0]
                self.assertEqual(model_part.thought_signature, b"sig-abc-123")
                self.assertEqual(model_part.function_call.id, "call-1042")

                # Tool response must be role="user" with matching name and id.
                fn_resp = second_req_contents[2].parts[0].function_response
                self.assertIsNotNone(fn_resp)
                self.assertEqual(fn_resp.name, "lookup_order")
                self.assertEqual(fn_resp.id, "call-1042")

    def test_checkpoint_round_trip_preserves_roles_and_signatures(self) -> None:
        client = _FakeClient()
        run_scenario(
            client=client,
            model="gemini-3.5-flash-lite",
            system_prompt="Test prompt.",
            scenario=self._base_scenario("normal"),
            call_fn=lambda fn: fn(),
        )
        second_req_contents = client.models.recorded_contents[1]
        dumped = json.dumps(_serialize_contents(second_req_contents))
        restored = _deserialize_contents(json.loads(dumped))
        self.assertEqual([c.role for c in restored], ["user", "model", "user"])
        self.assertEqual(restored[1].parts[0].thought_signature, b"sig-abc-123")
        self.assertEqual(restored[1].parts[0].function_call.id, "call-1042")
        self.assertEqual(restored[2].parts[0].function_response.id, "call-1042")


if __name__ == "__main__":
    unittest.main()
