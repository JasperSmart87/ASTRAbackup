"""Actual steering definitions with fake tensors/models: no torch/model/store boot."""
from __future__ import annotations

import ast
from contextlib import contextmanager
import math
from pathlib import Path
import sys
import threading
from types import ModuleType, SimpleNamespace as NS
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[1]


def definitions(filename, *, steering=False):
    tree = ast.parse((ROOT / filename).read_text(encoding="utf-8-sig"))
    body = [ast.ImportFrom(module="__future__", names=[ast.alias(name="annotations")], level=0)]
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            body.append(node)
        elif isinstance(node, ast.Import) and all(n.name in {
            "json", "math", "os", "time"} for n in node.names):
            body.append(node)
        elif isinstance(node, ast.ImportFrom) and node.module in {
            "typing", "contextlib", "functools", "threading"}:
            body.append(node)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(t, ast.Name) and t.id in {
                "_DEFAULT_COEFF", "_ARCH_MODEL_CLASS", "_PROFILES", "_MODE_MAP", "_DEDUP_WINDOW"} for t in targets):
                body.append(node)
    namespace = {"log": NS(info=Mock(), warn=Mock(), debug=Mock()), "_CACHE_TTL_S": 3600,
                 "__file__": str(ROOT / filename), "__name__": "isolated_steering"}
    exec(compile(ast.fix_missing_locations(ast.Module(body=body, type_ignores=[])), filename, "exec"), namespace)
    return NS(**namespace)


@pytest.fixture
def dm():
    return definitions("direct_model.py")


class Tensor:
    """Small list-backed tensor; only operations used by steering are modeled."""
    def __init__(self, value):
        self.value = value
        self.device = "cpu"
        self.dtype = "fixture"

    @property
    def shape(self):
        v, shape = self.value, []
        while isinstance(v, list):
            shape.append(len(v))
            v = v[0] if v else None
        return tuple(shape)

    def dim(self):
        return len(self.shape)

    def __getitem__(self, index):
        return Tensor(self.value[index])

    def to(self, *args, **kwargs):
        return self

    def cpu(self):
        return self

    def float(self):
        return self

    def item(self):
        return self.value

    def all(self):
        def values(v):
            return [x for sub in v for x in values(sub)] if isinstance(v, list) else [v]
        return Tensor(all(values(self.value)))

    def mean(self, dim=0, keepdim=False):
        assert dim == 0
        result = [sum(col) / len(col) for col in zip(*self.value)]
        return Tensor([result] if keepdim else result)

    def norm(self):
        return Tensor(math.sqrt(sum(v * v for v in self.value)))

    def __sub__(self, other):
        right = other.value
        if self.dim() == 2:
            if len(right) == 1:
                right = right * len(self.value)
            return Tensor([[x - y for x, y in zip(a, b)] for a, b in zip(self.value, right)])
        return Tensor([x - y for x, y in zip(self.value, right)])

    def __neg__(self):
        return Tensor([-v for v in self.value])

    def __truediv__(self, other):
        scale = other.value if isinstance(other, Tensor) else other
        return Tensor([v / scale for v in self.value])


@pytest.fixture
def torch_fake(monkeypatch):
    fake = ModuleType("torch")
    local = threading.local()
    @contextmanager
    def inference():
        old = getattr(local, "active", False)
        local.active = True
        try:
            yield
        finally:
            local.active = old
    fake.inference_mode = inference
    fake.is_inference = lambda: getattr(local, "active", False)
    fake.stack = lambda rows: Tensor([r.value for r in rows])
    def finite(value):
        def scan(v):
            return [scan(x) for x in v] if isinstance(v, list) else math.isfinite(v)
        return Tensor(scan(value.value))
    fake.isfinite = finite
    fake.dot = lambda a, b: Tensor(sum(x * y for x, y in zip(a.value, b.value)))
    fake.linalg = NS(svd=lambda *a, **kw: (None, Tensor([1]), Tensor([[-1, 0]])))
    monkeypatch.setitem(sys.modules, "torch", fake)
    return fake


def engine(dm):
    eng = dm.RepEngEngine(model_path="fixture-local-model")
    eng._available = True
    eng._model = NS(parameters=lambda: iter([NS(device="cpu")]), eval=Mock())
    eng._tokenizer = None
    eng._target_layers = [0]
    eng._hooks = NS(apply=Mock(), remove=Mock())
    return eng


def test_cache_binds_both_contrasts_and_target_layers(dm):
    eng = engine(dm)
    train = Mock(side_effect=lambda *args: NS(directions={0: Tensor([1, 0])}))
    dm.ControlVector.train = train
    eng.prime("careful", "rushed", "same-mode")
    eng.prime("careful", "rushed", "same-mode")
    assert train.call_count == 1
    eng.prime("different-positive", "rushed", "same-mode")
    eng.prime("different-positive", "different-negative", "same-mode")
    eng._target_layers = [1]
    eng.prime("different-positive", "different-negative", "same-mode")
    assert train.call_count == 4 and len(eng._cache) == 4


@pytest.mark.parametrize("axis", [[-1, 0], [1, 0]])
def test_svd_polarity_is_positive_labeled_contrast(dm, torch_fake, axis):
    torch_fake.linalg.svd = lambda *a, **kw: (None, Tensor([1]), Tensor([axis]))
    direction = dm._principal_direction(Tensor([[1, 1], [3, -1]]))
    assert direction.value == [1, 0]


@pytest.mark.parametrize("case", ["zero_singular", "orthogonal", "svd_error", "nonfinite_axis"])
def test_degenerate_svd_uses_labeled_mean(dm, torch_fake, case):
    def svd(*args, **kwargs):
        if case == "svd_error":
            raise RuntimeError("fixture SVD failure")
        return None, Tensor([0 if case == "zero_singular" else 1]), Tensor([
            [0, 1] if case == "orthogonal" else [float("nan"), 0] if case == "nonfinite_axis" else [-1, 0]])
    torch_fake.linalg.svd = svd
    assert dm._principal_direction(Tensor([[2, 0], [2, 0]])).value == [1, 0]


@pytest.mark.parametrize("values", [[[1, 0], [-1, 0]], [[float("inf"), 0], [1, 0]]])
def test_no_labeled_contrast_refuses_arbitrary_direction(dm, torch_fake, values):
    with pytest.raises(ValueError, match="labeled contrast"):
        dm._principal_direction(Tensor(values))


def test_collect_forward_is_inference_only(dm, torch_fake):
    calls = []
    def model(**kwargs):
        assert torch_fake.is_inference()
        calls.append(kwargs)
        return NS(hidden_states=(None, Tensor([[[1, 3], [3, 5]]])))
    result = dm._collect_hidden_states(model, lambda *a, **kw: {"input_ids": Tensor([[1, 2]])}, ["one", "two"], [0], "cpu")
    assert result[0].value == [[2, 4], [2, 4]] and len(calls) == 2
    assert not torch_fake.is_inference()


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("error", [RuntimeError, KeyboardInterrupt])
def test_failed_hook_install_removes_partial_hooks(dm, cached, error):
    eng = engine(dm)
    dm.ControlVector.train = Mock(return_value=NS(directions={}))
    if cached:
        eng.prime("yes", "no")
    previous = eng._hooks.remove.call_count
    eng._hooks.apply.side_effect = error("fixture partial hook installation")
    if error is KeyboardInterrupt:
        with pytest.raises(KeyboardInterrupt):
            eng.prime("yes", "no")
    else:
        eng.prime("yes", "no")
    assert eng._hooks.remove.call_count == previous + 2


@pytest.mark.parametrize("error", [RuntimeError, KeyboardInterrupt])
@pytest.mark.parametrize("fail_stage", ["attach", "merge"])
def test_partial_second_adapter_never_remains_available(dm, monkeypatch, error, fail_stage):
    eng = engine(dm)
    original = eng._model
    original.weights = []
    eng._cache["old"] = (object(), 0)
    ledger = NS(DEFAULT_LEDGER="unused", AdapterLedger=lambda _: NS(latest_trusted_for_base=lambda _, cat: cat),
                adapter_matches_base=lambda *_: (True, "fixture-compatible"))
    monkeypatch.setitem(sys.modules, "adapter_ledger_io", ledger)
    monkeypatch.setenv("ASTRA_ADAPTER_LOAD", "1")
    monkeypatch.setenv("ASTRA_ADAPTER_CATEGORY", "first,second")
    class Peft:
        @staticmethod
        def from_pretrained(model, directory):
            model.weights.append("attached-" + directory)
            if directory == "second" and fail_stage == "attach":
                raise error("fixture interrupted attachment")
            def merge():
                model.weights.append("merged-" + directory)
                if directory == "second" and fail_stage == "merge":
                    raise error("fixture interrupted merge")
                return model
            return NS(merge_and_unload=merge)
    monkeypatch.setitem(sys.modules, "peft", NS(PeftModel=Peft))
    with pytest.raises(KeyboardInterrupt if error is KeyboardInterrupt else RuntimeError):
        eng._maybe_attach_trusted_adapter("cpu")
    assert original.weights[:2] == ["attached-first", "merged-first"]
    assert eng._model is None and eng._tokenizer is None and not eng.available and eng._cache == {}
    assert dm.DirectModelClient(eng).query("must not generate") == "DirectModelClient unavailable."


def test_actual_load_cannot_advertise_partial_adapter_as_base(dm, torch_fake, monkeypatch):
    eng = engine(dm)
    eng._available = None
    partial = eng._model
    partial.weights = []
    scope = dm.RepEngEngine._load.__wrapped__.__globals__
    monkeypatch.setitem(scope, "_read_model_config", lambda _: {"model_type": "fixture", "num_hidden_layers": 4})
    monkeypatch.setitem(scope, "_ARCH_MODEL_CLASS", {"fixture": ("fixture_arch", "Model")})
    monkeypatch.setitem(sys.modules, "torchvision", ModuleType("torchvision"))
    torch_fake.cuda = NS(is_available=lambda: False)
    torch_fake.float32, torch_fake.bfloat16 = "fixture-f32", "fixture-bf16"
    torch_fake.set_num_threads, torch_fake.get_num_threads = lambda _: None, lambda: 1
    monkeypatch.setitem(sys.modules, "config", NS(CONFIG=NS(security=NS(repeng_cpu_threads=1))))
    transformer = ModuleType("transformers")
    transformer.AutoConfig = NS(from_pretrained=lambda *a, **kw: NS(text_config=None))
    transformer.AutoTokenizer = NS(from_pretrained=lambda *a, **kw: NS(pad_token=None, eos_token="fixture-eos"))
    monkeypatch.setitem(sys.modules, "transformers", transformer)
    arch = ModuleType("fixture_arch")
    arch.Model = NS(from_pretrained=lambda *a, **kw: partial)
    monkeypatch.setitem(sys.modules, "fixture_arch", arch)
    monkeypatch.setitem(sys.modules, "adapter_ledger_io", NS(DEFAULT_LEDGER="unused",
        AdapterLedger=lambda _: NS(latest_trusted_for_base=lambda *_: "fixture-adapter"),
        adapter_matches_base=lambda *_: (True, "fixture")))
    def interrupted(model, directory):
        model.weights.append("partial mutation")
        raise RuntimeError("fixture merge failed")
    monkeypatch.setitem(sys.modules, "peft", NS(PeftModel=NS(from_pretrained=interrupted)))
    monkeypatch.setenv("ASTRA_ADAPTER_LOAD", "1")
    assert not eng.available
    assert partial.weights == ["partial mutation"]
    assert eng._model is None and eng._tokenizer is None
    assert partial.eval.call_count == 0


def fake_generation(monkeypatch, eng, torch_fake, generate):
    transformer = ModuleType("transformers")
    transformer.StoppingCriteriaList = list
    criteria = ModuleType("transformers.generation.stopping_criteria")
    criteria.MaxTimeCriteria = lambda **kw: NS(**kw)
    criteria.StoppingCriteria = object
    monkeypatch.setitem(sys.modules, "transformers", transformer)
    monkeypatch.setitem(sys.modules, "transformers.generation.stopping_criteria", criteria)
    class Tokenizer:
        eos_token_id = 0
        def __call__(self, *a, **kw):
            return {"input_ids": Tensor([[1, 2]])}
        def decode(self, tokens, **kw):
            return "fixture result"
    eng._tokenizer = Tokenizer()
    eng._model.generate = generate


@pytest.mark.parametrize("failure", [None, RuntimeError, KeyboardInterrupt])
def test_generation_is_inference_only_and_always_detaches(dm, torch_fake, monkeypatch, failure):
    eng = engine(dm)
    def generate(**kwargs):
        assert torch_fake.is_inference()
        if failure:
            raise failure("fixture generation failed")
        return Tensor([[1, 2, 3]])
    fake_generation(monkeypatch, eng, torch_fake, generate)
    client = dm.DirectModelClient(eng)
    if failure is KeyboardInterrupt:
        with pytest.raises(KeyboardInterrupt):
            client.query("prompt")
    else:
        assert client.query("prompt").startswith("DirectModelClient error:") if failure else client.query("prompt") == "fixture result"
    assert eng._hooks.remove.call_count == 1 and not torch_fake.is_inference()


def test_generation_lock_blocks_other_thread_reset(dm, torch_fake, monkeypatch):
    eng = engine(dm)
    entered, release, reset_attempted, reset_done = [threading.Event() for _ in range(4)]
    answers = []
    def generate(**kwargs):
        assert torch_fake.is_inference()
        entered.set()
        assert release.wait(2)
        return Tensor([[1, 2, 3]])
    fake_generation(monkeypatch, eng, torch_fake, generate)
    def reset():
        reset_attempted.set()
        eng.reset()
        reset_done.set()
    producer = threading.Thread(target=lambda: answers.append(dm.DirectModelClient(eng).query("prompt")))
    contender = threading.Thread(target=reset)
    producer.start()
    try:
        assert entered.wait(2)
        contender.start()
        assert reset_attempted.wait(2)
        assert not reset_done.wait(.05)
    finally:
        release.set()
        producer.join(2)
        if contender.ident is not None:
            contender.join(2)
    assert not producer.is_alive() and not contender.is_alive()
    assert answers == ["fixture result"] and reset_done.is_set()


def test_actual_caller_groups_prime_and_reflection_with_cleanup(dm, monkeypatch):
    ste = definitions("steering_engine.py", steering=True)
    eng = engine(dm)
    caller = ste.SteeringEngine.__new__(ste.SteeringEngine)
    caller.enabled = True
    caller._repeng = eng
    caller._mode_fn = lambda: "repair"
    caller._ensure_repeng = Mock()
    observed = []
    def owned():
        assert eng._lock._is_owned()
    def prime(**kw):
        owned()
        observed.append("prime")
    def reflect(*args):
        owned()
        observed.append("reflection")
        return "fixture reflection"
    eng.prime = prime
    caller._get_steered_reflection = reflect
    monkeypatch.setenv("ASTRA_REPENG_FORCE", "1")
    answer = caller.get_injection([], "fixture project", 1)
    assert observed == ["prime", "reflection"] and "fixture reflection" in answer
    assert eng._hooks.remove.call_count == 1


def test_cached_or_failed_reflection_session_returns_neutral(dm):
    eng = engine(dm)
    with pytest.raises(RuntimeError):
        with eng.steering_session():
            raise RuntimeError("reflection failed before query")
    assert eng._hooks.remove.call_count == 1
