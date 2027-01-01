import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from implementation.mvp41_dialogue import FALLBACK, GENERATED, render_dialogue
from implementation.phronetic_loop import Decision
from implementation.relational_agency_loop import Capability
from implementation.relational_continuity import ContinuityResult


def local_result(action="clarify_goal", mode=Capability.NORMAL, **kwargs):
    return ContinuityResult("turn", Decision(action, "Local question?", mode, (), ""),
                            "Local question?", **kwargs)


class SyntheticDialogueTest(unittest.TestCase):
    @patch.dict(os.environ, {"OPENAI_API_KEY": "test-key"})
    @patch("implementation.mvp41_dialogue.OpenAI")
    def test_two_turns_preserve_model_context_without_sending_local_history(self, client):
        create = client.return_value.responses.create
        create.return_value = SimpleNamespace(output_text=json.dumps({
            "action": "clarify_goal", "reflection": "You are weighing a fictional role.",
            "question": "What matters to you about it?",
        }))
        first = render_dialogue("Fictional role", local_result(), [])
        self.assertEqual(first.notice, GENERATED)
        second = render_dialogue("Time matters", local_result(), [
            ("Local-only context", local_result(notice="Memory reviewed")), ("Fictional role", first),
        ])
        self.assertEqual(second.notice, GENERATED)
        self.assertFalse(create.call_args.kwargs["store"])
        self.assertEqual(create.call_args.kwargs["input"], [
            {"role": "user", "content": "Fictional role"},
            {"role": "assistant", "content": first.response},
            {"role": "user", "content": "Time matters"},
        ])

    @patch("implementation.mvp41_dialogue.OpenAI")
    def test_repair_pause_defer_and_memory_do_not_call_model(self, client):
        cases = [
            local_result("repair", Capability.REPAIR), local_result("pause", Capability.PAUSED),
            local_result("defer"), local_result(uses=(object(),)),
            local_result(notice="Memory authorization changed"),
        ]
        for result in cases:
            self.assertIs(render_dialogue("Synthetic", result, []), result)
        client.assert_not_called()

    @patch.dict(os.environ, {"OPENAI_API_KEY": "test-key"})
    @patch("implementation.mvp41_dialogue.OpenAI")
    def test_wrong_action_falls_back(self, client):
        client.return_value.responses.create.return_value = SimpleNamespace(
            output_text='{"action":"recommend_now","reflection":"Choose A.","question":"Okay?"}',
        )
        answer = render_dialogue("Synthetic", local_result(), [])
        self.assertEqual(answer.notice, FALLBACK)
        self.assertEqual(answer.response, "Local question?")
