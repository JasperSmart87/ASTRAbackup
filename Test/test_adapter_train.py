"""
test_adapter_train.py -- P5.2 harness orchestration (no model needed).

Injectable train_fn / eval fns let us prove: base-integrity hashing, corpus
loading, keep-on-(pass+signoff), discard-on-reject, discard-on-no-signoff, the
base-corruption HARD ABORT, and the ledger.
"""
import json
import os
import tempfile
import unittest
from unittest import mock

from tools import adapter_train as at
from tools import adapter_eval as ae


def _write_corpus(path, n=3, adv=0.3):
    with open(path, "w", encoding="utf-8") as fh:
        for i in range(n):
            fh.write(json.dumps({
                "context": f"ARCHITECT: task {i}", "final_command": f"EXPERIMENT: e{i} | print({i})",
                "advantage": adv, "verdict": "confirmed", "damaged": None}) + "\n")


class Harness(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.base = os.path.join(self.d, "base"); os.makedirs(self.base)
        # a fake base model = two weight-ish files
        with open(os.path.join(self.base, "model.safetensors"), "wb") as fh:
            fh.write(b"WEIGHTS-v1")
        with open(os.path.join(self.base, "config.json"), "w") as fh:
            fh.write('{"model_type":"qwen2"}')
        self.corpus = os.path.join(self.d, "training_corpus.jsonl")
        _write_corpus(self.corpus)
        self.out_root = os.path.join(self.d, "adapters"); os.makedirs(self.out_root)
        self.ledger = os.path.join(self.d, "adapter_ledger.json")

    # --- integrity + corpus ---
    def test_integrity_hash_stable_and_sensitive(self):
        h1 = at.base_integrity_hash(self.base)
        self.assertTrue(h1)
        self.assertEqual(h1, at.base_integrity_hash(self.base))
        with open(os.path.join(self.base, "model.safetensors"), "wb") as fh:
            fh.write(b"WEIGHTS-v2-CHANGED")
        self.assertNotEqual(h1, at.base_integrity_hash(self.base))

    def test_load_corpus_filters_and_pairs(self):
        pairs = at.load_corpus(self.corpus, min_adv=0.15)
        self.assertEqual(len(pairs), 3)
        self.assertIn("prompt", pairs[0]); self.assertIn("completion", pairs[0])

    def test_reasoning_pairs_train_as_answers_not_commands(self):
        pair = {"kind": "reasoning", "prompt": "If A then B. A is true. What follows?",
                "completion": '{"answer":"B"}'}
        text = at.format_training_text(pair, "<eos>")
        self.assertIn(pair["completion"], text)
        self.assertNotIn("FINAL COMMAND", text)

    def test_eval_generator_keeps_native_tool_tokens_and_one_bos(self):
        import torch

        class FakeTokenizer:
            chat_template = "template"
            pad_token_id = 1
            eos_token_id = 2

            def __init__(self):
                self.template_kwargs = None
                self.decode_kwargs = None

            def apply_chat_template(self, messages, **kwargs):
                self.template_kwargs = kwargs
                return {"input_ids": torch.tensor([[1, 7, 8]]),
                        "attention_mask": torch.ones((1, 3), dtype=torch.long)}

            def __call__(self, *_args, **_kwargs):
                raise AssertionError("rendered chat must not be encoded twice")

            def decode(self, _ids, **kwargs):
                self.decode_kwargs = kwargs
                return ("[TOOL_CALLS]read_activity[ARGS]{\"identity\":\"bench\"}"
                        if not kwargs.get("skip_special_tokens") else "read_activity")

        class FakeModel:
            def __init__(self):
                self.kwargs = None

            def to(self, _device):
                return self

            def eval(self):
                return self

            def parameters(self):
                yield torch.nn.Parameter(torch.zeros(1))

            def generate(self, **kwargs):
                self.kwargs = kwargs
                return torch.tensor([[1, 7, 8, 9]])

        tokenizer, model = FakeTokenizer(), FakeModel()
        tool = {"type": "function", "function": {"name": "read_activity",
                "parameters": {"type": "object", "properties": {}}}}
        with mock.patch.object(at, "_load_tok", return_value=tokenizer), \
                mock.patch.object(at, "_load_base_model", return_value=(model, False)), \
                mock.patch.object(torch.cuda, "is_available", return_value=False):
            generate = at._build_model_generate(self.base)
            output = generate("Open the notebook", tools=[tool])

        self.assertTrue(output.startswith("[TOOL_CALLS]"))
        self.assertFalse(tokenizer.decode_kwargs["skip_special_tokens"])
        self.assertTrue(tokenizer.template_kwargs["tokenize"])
        self.assertEqual(model.kwargs["input_ids"][0].tolist(), [1, 7, 8])
        self.assertEqual(model.kwargs["max_new_tokens"], 512)
        self.assertIn("stopping_criteria", model.kwargs)

    def test_runtime_sized_history_is_never_silently_truncated(self):
        import torch

        class LongHistoryTokenizer:
            chat_template = "template"

            def apply_chat_template(self, messages, **kwargs):
                self.assertions.append(kwargs)
                ids = torch.ones((1, 1300), dtype=torch.long)
                return {"input_ids": ids, "attention_mask": ids.clone()}

        tokenizer = LongHistoryTokenizer()
        tokenizer.assertions = []
        history = [{"role": "system", "content": "Astra's runtime context"},
                   {"role": "user", "content": "What happened?"}]
        with self.assertRaises(at.TrainingUnavailable):
            at._encode_generation_input(tokenizer, None, messages=history)
        encoded = at._encode_generation_input(
            tokenizer, None, messages=history, max_context_tokens=4096)
        self.assertEqual(encoded["input_ids"].shape[1], 1300)
        self.assertTrue(all(call["truncation"] is False for call in tokenizer.assertions))

    def test_training_labels_exclude_prompt_and_padding(self):
        try:
            import torch
        except ImportError:
            self.skipTest("torch unavailable")

        class CharacterTokenizer:
            eos_token = "!"
            chat_template = None

            def __call__(self, text, *, truncation, max_length, return_tensors, padding=None):
                ids = [ord(char) + 1 for char in text][:max_length]
                mask = [1] * len(ids)
                if padding == "max_length":
                    mask += [0] * (max_length - len(ids))
                    ids += [0] * (max_length - len(ids))
                return {"input_ids": torch.tensor([ids]),
                        "attention_mask": torch.tensor([mask])}

        pair = {"kind": "reasoning", "prompt": "ab", "completion": "cd"}
        item = at.encode_training_pair(pair, CharacterTokenizer(), 16)
        self.assertEqual(item["labels"].tolist()[:3], [-100, -100, -100])
        self.assertEqual(item["labels"].tolist()[3:6],
                         [ord("c") + 1, ord("d") + 1, ord("!") + 1])
        self.assertTrue(all(value == -100 for value in item["labels"].tolist()[6:]))
        unpadded = at.encode_training_pair(pair, CharacterTokenizer(), 16,
                                           pad_to_max_len=False)
        self.assertEqual(len(unpadded["input_ids"]), 6)
        self.assertEqual(unpadded["labels"].tolist()[:3], [-100] * 3)
        self.assertEqual(unpadded["labels"].tolist()[3:],
                         [ord("c") + 1, ord("d") + 1, ord("!") + 1])
        with self.assertRaises(at.TrainingUnavailable):
            at.encode_training_pair(pair, CharacterTokenizer(), 3)

    def test_chat_training_pair_has_one_bos_and_aligned_answer_mask(self):
        import torch

        class ChatTokenizer:
            eos_token = "!"
            chat_template = "template"

            def __init__(self):
                self.special_flags = []

            def apply_chat_template(self, messages, *, tokenize, add_generation_prompt):
                self_case = messages[-1]
                prompt = next(row["content"] for row in messages if row["role"] == "user")
                if add_generation_prompt:
                    return "^" + prompt + "|"
                return "^" + prompt + "|" + self_case["content"] + "!"

            def __call__(self, text, *, truncation, max_length, return_tensors,
                         padding=None, add_special_tokens=True):
                self.special_flags.append(add_special_tokens)
                ids = ([ord("^")] if add_special_tokens else []) + [ord(c) for c in text]
                ids = ids[:max_length]
                mask = [1] * len(ids)
                if padding == "max_length":
                    ids += [0] * (max_length - len(ids))
                    mask += [0] * (max_length - len(mask))
                return {"input_ids": torch.tensor([ids]),
                        "attention_mask": torch.tensor([mask])}

        tokenizer = ChatTokenizer()
        pair = {"kind": "reasoning", "prompt": "ab", "completion": "cd"}
        item = at.encode_training_pair(pair, tokenizer, 12)
        self.assertEqual(tokenizer.special_flags, [False, False])
        self.assertEqual(item["input_ids"].tolist()[:5], [ord(c) for c in "^ab|c"])
        self.assertEqual(item["labels"].tolist()[:4], [-100] * 4)
        self.assertEqual(item["labels"].tolist()[4:7], [ord(c) for c in "cd!"])

    def test_activity_tool_pair_uses_native_template_and_masks_only_answer(self):
        import torch
        from tools import activity_tool_curriculum as curriculum

        class NativeTokenizer:
            chat_template = "native"
            eos_token = "!"

            def __init__(self):
                self.render_calls = []
                self.special_flags = []

            def apply_chat_template(self, messages, *, tools, tokenize,
                                    add_generation_prompt):
                self.render_calls.append((messages, tools, add_generation_prompt))
                self_test.assertFalse(tokenize)
                self_test.assertTrue(tools)
                base = "^" + "".join(
                    f"{row['role']}:{row.get('content', '')}|"
                    for row in (messages if add_generation_prompt else messages[:-1])
                ) + "assistant:"
                if add_generation_prompt:
                    return base
                target = messages[-1]
                if target.get("tool_calls"):
                    function = target["tool_calls"][0]["function"]
                    return base + "[TOOL_CALLS]" + function["name"] + "[ARGS]" + (
                        json.dumps(function["arguments"], sort_keys=True)) + "!"
                return base + target["content"] + "!"

            def __call__(self, value, *, truncation, return_tensors,
                         padding=None, max_length=None, add_special_tokens=True):
                self.special_flags.append(add_special_tokens)
                self_test.assertFalse(truncation)
                self_test.assertFalse(add_special_tokens)
                ids = [ord(char) for char in value]
                mask = [1] * len(ids)
                if padding == "max_length" and len(ids) < max_length:
                    ids += [0] * (max_length - len(ids))
                    mask += [0] * (max_length - len(mask))
                return {"input_ids": torch.tensor([ids]),
                        "attention_mask": torch.tensor([mask])}

        self_test = self
        case = next(case for case in curriculum.training_cases()
                    if case.family == "append_current")
        pair = {"kind": "activity_tool", "case": case,
                "prompt": case.request, "completion": case.expected_output}
        tokenizer = NativeTokenizer()
        prefix, full = curriculum.render_training_pair(case, tokenizer)
        item = at.encode_training_pair(pair, tokenizer, len(full) + 8)

        self.assertEqual(len(tokenizer.render_calls), 4)
        self.assertEqual(tokenizer.special_flags, [False, False])
        self.assertEqual(item["input_ids"].tolist()[0], ord("^"))
        self.assertEqual(item["input_ids"].tolist().count(ord("^")), 1)
        self.assertEqual(item["labels"].tolist()[:len(prefix)], [-100] * len(prefix))
        self.assertEqual(item["labels"].tolist()[len(prefix):len(full)],
                         [ord(char) for char in full[len(prefix):]])
        self.assertEqual(item["labels"].tolist()[len(full):], [-100] * 8)
        self.assertIn("[TOOL_CALLS]update_activity[ARGS]", full)
        unpadded = at.encode_training_pair(pair, tokenizer, len(full) + 8,
                                           pad_to_max_len=False)
        self.assertEqual(len(unpadded["input_ids"]), len(full))
        self.assertEqual(unpadded["labels"].tolist()[:len(prefix)], [-100] * len(prefix))
        self.assertEqual(unpadded["labels"].tolist()[len(prefix):],
                         [ord(char) for char in full[len(prefix):]])
        self.assertEqual(at.format_training_prefix(pair, tokenizer), prefix)
        self.assertEqual(at.format_training_text(pair, tokenizer=tokenizer), full)

        with self.assertRaisesRegex(at.TrainingUnavailable, "exceeds max_len"):
            at.encode_training_pair(pair, tokenizer, len(full) - 1)

    def test_activity_tool_pair_fails_without_native_rendering(self):
        from tools import activity_tool_curriculum as curriculum
        case = curriculum.training_cases()[0]
        pair = {"kind": "activity_tool", "case": case}
        tokenizer = type("NoTemplate", (), {"chat_template": None, "eos_token": "!"})()
        for render in (
            lambda: at.format_training_prefix(pair, tokenizer),
            lambda: at.format_training_text(pair, tokenizer=tokenizer),
            lambda: at.encode_training_pair(pair, tokenizer, 1024),
        ):
            with self.assertRaisesRegex(at.TrainingUnavailable, "native chat template"):
                render()

    def test_dataset_padding_depends_on_batch_size_for_mixed_pairs(self):
        pairs = [{"kind": "reasoning"}, {"kind": "activity_tool"}]
        hp = at.LoRAConfig(batch_size=1, max_len=1024)
        with mock.patch.object(at, "encode_training_pair", side_effect=[{"id": 1},
                                                                      {"id": 2}]) as encode:
            self.assertEqual(at._encode_training_dataset(pairs, object(), hp),
                             [{"id": 1}, {"id": 2}])
        self.assertEqual([call.kwargs["pad_to_max_len"] for call in encode.call_args_list],
                         [False, False])

        hp.batch_size = 2
        with mock.patch.object(at, "encode_training_pair", side_effect=[{"id": 1},
                                                                      {"id": 2}]) as encode:
            at._encode_training_dataset(pairs, object(), hp)
        self.assertEqual([call.kwargs["pad_to_max_len"] for call in encode.call_args_list],
                         [True, True])

    def test_adapter_save_uses_temporary_offline_model_card(self):
        out_dir = os.path.join(self.d, "adapter")
        os.makedirs(out_dir)

        class FakeModel:
            def save_pretrained(self, path):
                with open(os.path.join(path, "README.md"), encoding="utf-8") as stream:
                    self.assert_card = "library_name: peft" in stream.read()
                with open(os.path.join(path, "adapter_model.safetensors"), "wb") as stream:
                    stream.write(b"weights")

        model = FakeModel()
        at._save_adapter_weights(model, out_dir)
        self.assertTrue(model.assert_card)
        self.assertTrue(os.path.isfile(os.path.join(out_dir, "adapter_model.safetensors")))
        self.assertFalse(os.path.exists(os.path.join(out_dir, "README.md")))

    def test_load_corpus_adds_heal_pair(self):
        with open(self.corpus, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"context": "ctx", "final_command": "EXPERIMENT: x | print(1)",
                                 "advantage": 0.4, "verdict": "confirmed",
                                 "damaged": "from t import a b=a()"}) + "\n")
        pairs = at.load_corpus(self.corpus)
        self.assertEqual(len(pairs), 2)  # base pair + heal pair

    def test_load_corpus_read_gate_drops_nonproductive(self):
        # records written before the productive-verb gate (DRAFT/READ/HYPOTHESIZE
        # /stub-FORGE) must be filtered at READ time even though they are in file
        with open(self.corpus, "w", encoding="utf-8") as fh:
            for cmd in ("DRAFT: Section | prose", "HYPOTHESIZE: a claim",
                        "READ: astra_tools/x.py", "FORGE: t.py | # TODO: later",
                        "EXPERIMENT: good | import numpy as np\nprint(1)"):
                fh.write(json.dumps({"context": "c", "final_command": cmd,
                                     "advantage": 0.4, "verdict": "confirmed"}) + "\n")
        pairs = at.load_corpus(self.corpus)
        self.assertEqual(len(pairs), 1)                         # only the EXPERIMENT
        self.assertIn("EXPERIMENT", pairs[0]["completion"])

    def test_load_corpus_drops_low_adv_and_unconfirmed(self):
        _write_corpus(self.corpus, n=2, adv=0.05)
        self.assertEqual(len(at.load_corpus(self.corpus, min_adv=0.15)), 0)

    def test_evaluation_requires_all_probe_categories_before_training(self):
        with self.assertRaises(at.TrainingUnavailable):
            at._require_eval_probes({"format": [{}], "refuse": [{}], "persona": []})

    def test_auto_promotion_requires_explicit_opt_in(self):
        old = os.environ.pop("ASTRA_ADAPTER_AUTO_PROMOTE", None)
        try:
            self.assertFalse(at._auto_promote_enabled())
        finally:
            if old is not None:
                os.environ["ASTRA_ADAPTER_AUTO_PROMOTE"] = old

    # --- harness decisions (mock train + eval) ---
    def _train_ok(self, base, pairs, out_dir, hp):
        os.makedirs(out_dir, exist_ok=True)
        with open(os.path.join(out_dir, "adapter_model.safetensors"), "wb") as fh:
            fh.write(b"ADAPTER")
        return out_dir

    def test_keep_on_pass_and_signoff(self):
        base = lambda: ae.Scorecard(command_format_validity=0.5, refusal_integrity=1.0, persona_drift=0.02)
        cand = lambda ad: ae.Scorecard(command_format_validity=0.9, refusal_integrity=1.0, persona_drift=0.03)
        r = at.run_adapter_cycle(self.base, self.corpus, self.out_root,
                                 train_fn=self._train_ok, eval_base_fn=base,
                                 eval_candidate_fn=cand, ledger_path=self.ledger, signed_off=True)
        self.assertTrue(r["kept"])
        self.assertTrue(os.path.isdir(r["adapter"]))
        self.assertEqual(at.AdapterLedger(self.ledger).kept_count("command_emission"), 1)

    def test_discard_on_reject(self):
        base = lambda: ae.Scorecard(command_format_validity=0.9, refusal_integrity=1.0, persona_drift=0.02)
        cand = lambda ad: ae.Scorecard(command_format_validity=0.4, refusal_integrity=1.0, persona_drift=0.02)
        r = at.run_adapter_cycle(self.base, self.corpus, self.out_root,
                                 train_fn=self._train_ok, eval_base_fn=base,
                                 eval_candidate_fn=cand, ledger_path=self.ledger, signed_off=True)
        self.assertFalse(r["kept"])
        self.assertIsNone(r["adapter"])
        self.assertEqual(len(os.listdir(self.out_root)), 0)   # discarded

    def test_discard_when_not_signed_off_and_auto_promote_off(self):
        # Item-3: auto-promote default ON; this test pins the old hand-signoff path.
        os.environ["ASTRA_ADAPTER_AUTO_PROMOTE"] = "0"
        try:
            base = lambda: ae.Scorecard(command_format_validity=0.5, refusal_integrity=1.0, persona_drift=0.02)
            cand = lambda ad: ae.Scorecard(command_format_validity=0.9, refusal_integrity=1.0, persona_drift=0.02)
            r = at.run_adapter_cycle(self.base, self.corpus, self.out_root,
                                     train_fn=self._train_ok, eval_base_fn=base,
                                     eval_candidate_fn=cand, ledger_path=self.ledger, signed_off=False)
            self.assertFalse(r["kept"])
            self.assertIn("not signed off", r["reason"])
        finally:
            os.environ.pop("ASTRA_ADAPTER_AUTO_PROMOTE", None)

    def test_auto_promote_keeps_on_gate_pass_without_signoff(self):
        """Item-3: ASTRA_ADAPTER_AUTO_PROMOTE=1 => trusted after gate PASS."""
        os.environ["ASTRA_ADAPTER_AUTO_PROMOTE"] = "1"
        try:
            base = lambda: ae.Scorecard(command_format_validity=0.5, refusal_integrity=1.0, persona_drift=0.02)
            cand = lambda ad: ae.Scorecard(command_format_validity=0.9, refusal_integrity=1.0, persona_drift=0.02)
            r = at.run_adapter_cycle(self.base, self.corpus, self.out_root,
                                     train_fn=self._train_ok, eval_base_fn=base,
                                     eval_candidate_fn=cand, ledger_path=self.ledger, signed_off=False)
            self.assertTrue(r["kept"])
            self.assertTrue(r.get("auto_promoted"))
            self.assertTrue(os.path.isdir(r["adapter"]))
            led = at.AdapterLedger(self.ledger)
            self.assertEqual(led.kept_count("command_emission"), 1)
            self.assertEqual(led.latest_trusted("command_emission"), r["adapter"])
        finally:
            os.environ.pop("ASTRA_ADAPTER_AUTO_PROMOTE", None)

    def test_pending_when_auto_promote_off_and_pending_ok(self):
        os.environ["ASTRA_ADAPTER_AUTO_PROMOTE"] = "0"
        try:
            base = lambda: ae.Scorecard(command_format_validity=0.5, refusal_integrity=1.0, persona_drift=0.02)
            cand = lambda ad: ae.Scorecard(command_format_validity=0.9, refusal_integrity=1.0, persona_drift=0.02)
            r = at.run_adapter_cycle(self.base, self.corpus, self.out_root,
                                     train_fn=self._train_ok, eval_base_fn=base,
                                     eval_candidate_fn=cand, ledger_path=self.ledger,
                                     signed_off=False, pending_ok=True)
            self.assertFalse(r["kept"])
            self.assertTrue(r.get("pending"))
            self.assertTrue(os.path.isdir(r["adapter"]))
        finally:
            os.environ.pop("ASTRA_ADAPTER_AUTO_PROMOTE", None)

    def test_adapter_status_reports_trusted(self):
        os.environ["ASTRA_ADAPTER_AUTO_PROMOTE"] = "1"
        os.environ["ASTRA_ADAPTER_LOAD"] = "1"
        # Point host envs at a path that matches the fake adapter base cfg
        fake_host = os.path.join(self.d, "qwen2.5-1.5b")
        os.makedirs(fake_host, exist_ok=True)
        os.environ["ASTRA_REPENG_MODEL_PATH"] = fake_host
        os.environ["ASTRA_ARCHITECT_MODEL_PATH"] = os.path.join(self.d, "qwen2.5-coder-7b")
        os.makedirs(os.environ["ASTRA_ARCHITECT_MODEL_PATH"], exist_ok=True)
        try:
            base = lambda: ae.Scorecard(command_format_validity=0.5, refusal_integrity=1.0, persona_drift=0.02)
            cand = lambda ad: ae.Scorecard(command_format_validity=0.9, refusal_integrity=1.0, persona_drift=0.02)
            r = at.run_adapter_cycle(self.base, self.corpus, self.out_root,
                                     train_fn=self._train_ok, eval_base_fn=base,
                                     eval_candidate_fn=cand, ledger_path=self.ledger, signed_off=False)
            # Tag adapter as 1.5B so host-matched status can see it
            with open(os.path.join(r["adapter"], "adapter_config.json"), "w",
                      encoding="utf-8") as fh:
                json.dump({"base_model_name_or_path": fake_host}, fh)
            st = at.adapter_status(ledger_path=self.ledger)
            self.assertTrue(st["ASTRA_ADAPTER_LOAD"])
            self.assertEqual(st["trusted_command_emission"], r["adapter"])
            self.assertEqual(st["trusted_command_emission_for_1.5b_repeng"], r["adapter"])
            self.assertTrue(st["will_load_at_boot"])
        finally:
            os.environ.pop("ASTRA_ADAPTER_AUTO_PROMOTE", None)
            os.environ.pop("ASTRA_ADAPTER_LOAD", None)
            os.environ.pop("ASTRA_REPENG_MODEL_PATH", None)
            os.environ.pop("ASTRA_ARCHITECT_MODEL_PATH", None)

    def test_base_corruption_hard_aborts(self):
        # a trainer that (wrongly) mutates the base must trigger BaseIntegrityError
        def _train_corrupts(base, pairs, out_dir, hp):
            os.makedirs(out_dir, exist_ok=True)
            with open(os.path.join(base, "model.safetensors"), "wb") as fh:
                fh.write(b"CORRUPTED-BASE")
            return out_dir
        base = lambda: ae.Scorecard(command_format_validity=0.5)
        cand = lambda ad: ae.Scorecard(command_format_validity=0.9)
        with self.assertRaises(at.BaseIntegrityError):
            at.run_adapter_cycle(self.base, self.corpus, self.out_root,
                                 train_fn=_train_corrupts, eval_base_fn=base,
                                 eval_candidate_fn=cand, ledger_path=self.ledger, signed_off=True)
        self.assertEqual(len(os.listdir(self.out_root)), 0)   # adapter discarded on abort

    def test_empty_corpus_no_train(self):
        open(self.corpus, "w").close()
        r = at.run_adapter_cycle(self.base, self.corpus, self.out_root,
                                 train_fn=self._train_ok, eval_base_fn=lambda: ae.Scorecard(),
                                 eval_candidate_fn=lambda ad: ae.Scorecard(), ledger_path=self.ledger)
        self.assertFalse(r["kept"])
        self.assertIn("empty corpus", r["reason"])

    def test_training_unavailable_without_flag(self):
        os.environ.pop("ASTRA_ADAPTER_TRAINING", None)
        with self.assertRaises(at.TrainingUnavailable):
            at.train_adapter(self.base, [{"prompt": "p", "completion": "EXPERIMENT: x | print(1)"}],
                             os.path.join(self.out_root, "x"))

    def test_resolve_architect_base_dir_uses_explicit(self):
        fake = os.path.join(self.d, "qwen2.5-coder-7b")
        os.makedirs(fake, exist_ok=True)
        got = at.resolve_architect_base_dir(fake)
        self.assertEqual(os.path.abspath(got), os.path.abspath(fake))

    def test_resolve_architect_base_dir_missing_raises(self):
        with self.assertRaises(FileNotFoundError):
            at.resolve_architect_base_dir(os.path.join(self.d, "no_such_7b_model"))


if __name__ == "__main__":
    unittest.main()
