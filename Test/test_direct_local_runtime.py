"""Direct-mode boundaries, checkpoint selection and real Ministral tool syntax."""
import ast
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import local_runtime as runtime
import local_architect
import local_vision
import llm


def test_prefill_cache_release_never_stops_or_repeats(monkeypatch):
    release = Mock()
    monkeypatch.setattr(runtime, 'release_inference_cache', release)
    criterion = runtime.PrefillCacheRelease()
    assert criterion(None) is False
    assert criterion(None) is False
    release.assert_called_once_with('after_prefill')


class CheckpointTests(unittest.TestCase):
    def test_explicit_path_wins_over_default(self):
        with tempfile.TemporaryDirectory() as root:
            p = Path(root) / "models" / "ministral-3-3b-bf16"
            p.mkdir(parents=True)
            (p / "config.json").write_text("{}")
            explicit = str(Path(root) / "custom")
            self.assertEqual(runtime.resolve_model_path(root, explicit), explicit)

    def test_bf16_precedes_fp8(self):
        with tempfile.TemporaryDirectory() as root:
            for name in ("ministral-3-3b", "ministral-3-3b-bf16"):
                p = Path(root) / "models" / name
                p.mkdir(parents=True)
                (p / "config.json").write_text("{}")
            self.assertTrue(runtime.resolve_model_path(root).endswith("-bf16"))

    def test_missing_explicit_path_is_not_silently_replaced(self):
        with patch.dict(os.environ, {"ASTRA_ARCHITECT_MODEL_PATH": "missing-checkpoint"}):
            self.assertEqual(local_architect.LocalArchitect._resolve_model_path(),
                             str(Path("missing-checkpoint").resolve()))

    def test_model_class_and_no_download(self):
        with tempfile.TemporaryDirectory() as root:
            causal, vision = Mock(), Mock()
            fake = SimpleNamespace(AutoModelForCausalLM=causal,
                                   AutoModelForImageTextToText=vision)
            with patch.dict("sys.modules", {"transformers": fake}):
                for config, expected, other in (({}, causal, vision),
                        ({"vision_config": {"model_type": "pixtral"}}, vision, causal)):
                    causal.reset_mock(); vision.reset_mock()
                    (Path(root) / "config.json").write_text(json.dumps(config))
                    runtime.load_model(root, device_map={"": 0})
                    expected.from_pretrained.assert_called_once_with(
                        root, device_map={"": 0}, local_files_only=True,
                        **({'dtype':'auto'} if config.get('vision_config') else {}))
                    other.from_pretrained.assert_not_called()

    def test_boot_keeps_explicit_paths(self):
        # Execute only the pure boot helper, never app.py's hardware startup.
        source = Path(local_architect.__file__).with_name("app.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        function = next(n for n in tree.body if isinstance(n, ast.FunctionDef)
                        and n.name == "_pin_local_model_env")
        scope = {"_os": os}
        exec(compile(ast.Module(body=[function], type_ignores=[]), "boot_helper", "exec"), scope)
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, {
                "ASTRA_LLM_MODE": "local", "ASTRA_ARCHITECT_MODEL_PATH": root,
                "ASTRA_VISION_MODEL_PATH": root}, clear=True):
            scope["_pin_local_model_env"](root)
            self.assertEqual(os.environ["ASTRA_ARCHITECT_MODEL_PATH"], root)
            self.assertEqual(os.environ["ASTRA_VISION_MODEL_PATH"], root)
            self.assertEqual(os.environ["ASTRA_LLM_LOCAL_ONLY"], "1")


class ToolTests(unittest.TestCase):
    tools = [{"type": "function", "function": {"name": "READ"}}]

    def test_reasoning_is_never_an_executable_tool_call(self):
        tokenizer = SimpleNamespace(decode=lambda tokens, **kwargs: ''.join(map(chr, tokens)))
        stop = runtime.NativeToolStop(tokenizer, 0, self.tools)
        thought = '[THINK]Example: [TOOL_CALLS]READ[ARGS]{"path":"wrong"}'
        self.assertFalse(stop([list(map(ord, thought))]))
        final = thought + '[/THINK][TOOL_CALLS]READ[ARGS]{"path":"right"}'
        self.assertTrue(stop([list(map(ord, final))]))
        _, calls = runtime.parse_tool_response(stop.text, self.tools)
        self.assertEqual(json.loads(calls[0]['function']['arguments'])['path'], 'right')
        with self.assertRaisesRegex(ValueError, 'without a final answer'):
            runtime.parse_tool_response(thought, self.tools)
        with self.assertRaisesRegex(ValueError, 'without a final answer'):
            runtime.parse_tool_response('[THINK]first[/THINK]' + thought, self.tools)
        self.assertEqual(runtime.final_content('[THINK]private[/THINK]Hello.'), 'Hello.')

    def test_reasoning_budget_reserves_an_answer_phase(self):
        import torch
        tokenizer = SimpleNamespace(encode=lambda s, **kw: [3 if s == '[THINK]' else 4], eos_token_id=2)
        budget = runtime.ReasoningBudget(tokenizer, 1, 2)
        def chosen(tokens):
            scores = torch.zeros((1,10))
            scores[:,2] = 5
            return budget(torch.tensor([tokens]), scores).argmax().item()
        self.assertEqual(chosen([1]), 3)
        self.assertEqual(chosen([1,3,7,8]), 4)
        self.assertEqual(chosen([1,3,7]), 4)  # EOS closes thinking before ending the answer.
        self.assertEqual(chosen([1,3,7,4]), 2)

    def test_reasoning_budget_supports_multi_token_markers(self):
        import torch
        tokenizer = SimpleNamespace(encode=lambda s, **kw: [3,4] if s == '[THINK]' else [5,6], eos_token_id=2)
        budget = runtime.ReasoningBudget(tokenizer, 1, 1)
        tokens = [1]
        forced = []
        for _ in range(6):
            scores = torch.zeros((1,10))
            scores[:,7] = 10
            next_token = budget(torch.tensor([tokens]), scores).argmax().item()
            tokens.append(next_token)
            forced.append(next_token)
        self.assertEqual(forced, [3,4,7,5,6,7])

    def test_alternative_tokenization_of_closing_marker_ends_reasoning(self):
        import torch
        tokenizer = SimpleNamespace(encode=lambda s, **kw: [3,4] if s == '[THINK]' else [5,6],
            decode=lambda ids, **kw: '[THINK]draft[/THINK]' if 9 in ids else '[THINK]draft', eos_token_id=2)
        budget = runtime.ReasoningBudget(tokenizer, 1, 10)
        scores = torch.zeros((1,12))
        scores[:,2] = 5
        self.assertEqual(budget(torch.tensor([[1,3,4,7,9]]), scores).argmax().item(),2)

    def test_native_generation_stops_before_a_malformed_second_call(self):
        tokenizer = SimpleNamespace(decode=lambda tokens, **kwargs: ''.join(map(chr, tokens)))
        stop = runtime.NativeToolStop(tokenizer, 2, self.tools)
        first = '[TOOL_CALLS]READ[ARGS]{"path":"a} [TOOL_CALLS].py"}'
        full = first + '[TOOL_CALLS]READ[ARGS]{broken'
        generated = [0, 0]
        for character in full:
            generated.append(ord(character))
            if stop([generated]):
                break
        self.assertEqual(stop.text, first)
        _, calls = runtime.parse_tool_response(stop.text, self.tools)
        self.assertEqual(json.loads(calls[0]['function']['arguments'])['path'], 'a} [TOOL_CALLS].py')

    def test_native_stop_does_not_accept_partial_or_unknown_calls(self):
        tokenizer = SimpleNamespace(decode=lambda tokens, **kwargs: ''.join(map(chr, tokens)))
        for raw in ('[TOOL_CALLS]READ[ARGS]{"path":', '[TOOL_CALLS]DELETE[ARGS]{}', 'Hello'):
            stop = runtime.NativeToolStop(tokenizer, 0, self.tools)
            self.assertFalse(stop([list(map(ord, raw))]))
            self.assertIsNone(stop.text)

    def test_native_mistral_format(self):
        content, calls = runtime.parse_tool_response(
            'Checking.[TOOL_CALLS]READ[ARGS]{"path":"a.py"}</s>', self.tools)
        self.assertEqual(content, "Checking.")
        self.assertEqual(json.loads(calls[0]["function"]["arguments"]), {"path": "a.py"})

    def test_multiple_calls_and_marker_inside_json(self):
        _, calls = runtime.parse_tool_response(
            '[TOOL_CALLS]READ[ARGS]{"path":"[TOOL_CALLS]"}'
            '[TOOL_CALLS]READ[ARGS]{"path":"b.py"}', self.tools)
        self.assertEqual(len(calls), 2)

    def test_invalid_calls_are_not_executable(self):
        for raw in ('[TOOL_CALLS]', '[TOOL_CALLS]DELETE[ARGS]{}', '[TOOL_CALLS]READ[ARGS]{',
                    '[TOOL_CALLS]READ[ARGS][]', '[TOOL_CALLS]READ[ARGS]{} trailing',
                    '[TOOL_CALLS]READ[ARGS]{}[TOOL_CALLS]'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                runtime.parse_tool_response(raw, self.tools)

    def test_plain_answer_stays_plain(self):
        self.assertEqual(runtime.parse_tool_response("Hello.</s>", self.tools), ("Hello.", []))

    def test_tool_generation_preserves_schema_and_decoder(self):
        inst = Mock()
        inst.generate.return_value = '[TOOL_CALLS]READ[ARGS]{"path":"a.py"}</s>'
        inst._tokenizer.eos_token = "</s>"
        with patch.object(local_architect.LocalArchitect, "instance", return_value=inst):
            _, calls = local_architect.generate_tools([], self.tools, max_tokens=55)
        self.assertEqual(calls[0]["function"]["name"], "READ")
        inst.generate.assert_called_once_with([], temp=0.4, max_tokens=55, tools=self.tools, cancelled=None)

    def test_cancelled_generation_discards_partial_tool_arguments(self):
        inst = Mock()
        inst.generate.return_value = '[TOOL_CALLS]READ[ARGS]{"path":'
        with patch.object(local_architect.LocalArchitect, 'instance', return_value=inst):
            answer = local_architect.generate_tools([], self.tools, cancelled=lambda: True)
        self.assertEqual(answer, ('', []))


class ServerBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {"ASTRA_LLM_LOCAL_ONLY": "1",
                                         "ASTRA_LLM_MODE": "local"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.client = llm.LLMClient.__new__(llm.LLMClient)
        self.client.cfg = llm.CONFIG
        self.client._client = Mock()
        self.client._client.chat.completions.create.side_effect = AssertionError("server called")
        self.client._online = True
        self.client._cache = {}
        self.client._cache_size = 10

    def tearDown(self):
        self.client._client.chat.completions.create.assert_not_called()

    def test_probe_uses_local_weights(self):
        with patch.object(local_architect, "generate", return_value="Hello") as generate:
            self.assertTrue(self.client.probe())
            generate.assert_called_once()

    def test_failed_probe_is_offline(self):
        with patch.object(local_architect, "generate", side_effect=RuntimeError("load failed")):
            self.assertFalse(self.client.probe())

    def test_missing_vision_never_calls_server(self):
        with patch.object(local_vision, "should_route_vision_local", return_value=False):
            self.assertTrue(self.client.vision("Look", "image").startswith("VISION UNAVAILABLE"))

    def test_failed_vision_never_calls_server(self):
        with patch.object(local_vision, "should_route_vision_local", return_value=True), \
             patch.object(local_vision, "describe", side_effect=RuntimeError("bad weights")):
            self.assertTrue(self.client.vision("Look", "image").startswith("VISION UNAVAILABLE"))
        self.assertTrue(self.client.online)  # Vision failure does not imply text failure.

    def test_successful_vision_is_returned(self):
        with patch.object(local_vision, "should_route_vision_local", return_value=True), \
             patch.object(local_vision, "describe", return_value="A red square"):
            self.assertEqual(self.client.vision("Look", "image"), "A red square")

    def test_tools_use_local_weights(self):
        with patch.object(local_architect, "generate_tools", return_value=("", ["call"])) as call:
            self.assertEqual(self.client.query_tools("Read", tools=ToolTests.tools), ("", ["call"]))
            call.assert_called_once()

    def test_failed_tools_do_not_fall_back(self):
        with patch.object(local_architect, "generate_tools", side_effect=ValueError("bad call")):
            self.assertEqual(self.client.query_tools("Read", tools=ToolTests.tools), ("", []))

    def test_context_does_not_query_server(self):
        with patch("urllib.request.urlopen", side_effect=AssertionError("network")):
            self.assertEqual(llm._loaded_context("http://localhost:1234/v1"), (0, 0))

    def test_text_failure_does_not_fall_back(self):
        with patch.object(local_architect, "generate", return_value=None):
            self.assertEqual(self.client.query("Hello", system="Test"), llm.OFFLINE_REPLY)


class ApiCompatibilityTests(unittest.TestCase):
    def test_api_probe_still_uses_server(self):
        client = llm.LLMClient.__new__(llm.LLMClient)
        client.cfg = llm.CONFIG
        client._online = False
        client._client = Mock()
        client._client.chat.completions.create.return_value = SimpleNamespace(choices=[object()])
        with patch.dict(os.environ, {"ASTRA_LLM_MODE": "api", "ASTRA_LLM_LOCAL_ONLY": "0"}), \
             patch.object(local_architect, "generate") as local:
            self.assertTrue(client.probe())
            client._client.chat.completions.create.assert_called_once()
            local.assert_not_called()

    def test_api_tools_still_use_server(self):
        client = llm.LLMClient.__new__(llm.LLMClient)
        client.cfg = llm.CONFIG
        client._client = Mock()
        message = SimpleNamespace(content="", tool_calls=["api-call"])
        client._client.chat.completions.create.return_value = SimpleNamespace(
            choices=[SimpleNamespace(message=message)])
        with patch.dict(os.environ, {"ASTRA_LLM_MODE": "api", "ASTRA_LLM_LOCAL_ONLY": "0"}):
            self.assertEqual(client.query_tools("Read", tools=ToolTests.tools), ("", ["api-call"]))
            client._client.chat.completions.create.assert_called_once()


if __name__ == "__main__":
    unittest.main()
