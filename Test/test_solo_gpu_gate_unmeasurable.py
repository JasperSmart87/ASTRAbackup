"""A CPU-only torch must not read as 'no VRAM free' and block solo turns / voice (AMD + Vulkan llama-server)."""
import sys
import textwrap
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import gpu_slot  # noqa: E402
import voice_invite  # noqa: E402

APP = Path(__file__).resolve().parents[1] / 'app.py'


def _fake_torch(monkeypatch, cuda):
    t = types.SimpleNamespace(cuda=types.SimpleNamespace(
        is_available=lambda: cuda, mem_get_info=lambda: (int(2e9), int(32e9))))
    monkeypatch.setitem(sys.modules, 'torch', t)


def test_cpu_torch_is_not_measurable(monkeypatch):
    _fake_torch(monkeypatch, False)
    assert gpu_slot.vram_measurable() is False
    assert gpu_slot.free_vram_gb() == 0.0
    assert gpu_slot.gate_blocks_on_vram() is False


def test_cuda_torch_is_measurable_and_blocks(monkeypatch):
    _fake_torch(monkeypatch, True)
    assert gpu_slot.vram_measurable() is True
    assert gpu_slot.gate_blocks_on_vram() is True


def test_switch_zero_restores_blocking(monkeypatch):
    _fake_torch(monkeypatch, False)
    monkeypatch.setenv('ASTRA_GPU_GATE_UNMEASURABLE_OPEN', '0')
    assert gpu_slot.gate_blocks_on_vram() is True


def test_voice_gate_unknown_on_cpu_torch(monkeypatch):
    _fake_torch(monkeypatch, False)
    monkeypatch.setitem(sys.modules, 'local_architect',
                        types.SimpleNamespace(LocalArchitect=types.SimpleNamespace(_instance=None)))
    assert voice_invite.gpu_ready() is None


def test_voice_gate_still_holds_on_real_low_vram(monkeypatch):
    _fake_torch(monkeypatch, True)
    monkeypatch.setitem(sys.modules, 'local_architect',
                        types.SimpleNamespace(LocalArchitect=types.SimpleNamespace(_instance=None)))
    assert voice_invite.gpu_ready() is False   # 2 GB free < 5.5


def test_voice_gate_switch_zero_blocks_again(monkeypatch):
    _fake_torch(monkeypatch, False)
    monkeypatch.setenv('ASTRA_GPU_GATE_UNMEASURABLE_OPEN', '0')
    monkeypatch.setitem(sys.modules, 'local_architect',
                        types.SimpleNamespace(LocalArchitect=types.SimpleNamespace(_instance=None)))
    assert voice_invite.gpu_ready() is False


def _available(monkeypatch):
    """The real available() source from app.py with every other gate open."""
    src = APP.read_text(encoding='utf-8')
    i = src.index('    def available():')
    src = src[i:src.index('\n    result = activity_review.run(', i)]
    ns = {'_bounded_autonomy_allowed': lambda: True, '_discord_voice_busy': lambda: False,
          '_voice_gate_log_on': lambda: False, '_impulse_cfg': lambda k, d: d,
          '_in_conversation': lambda m: False, '_shutting_down': False, 'brain': object(),
          '_sitting_in_progress': lambda: False, 'watch_status': lambda: {'on': False},
          '_MIC_OPEN': [False], '_voice_owner_idle_min': lambda: 1.0, '_VOICE_GATE_LOG_AT': [0.0],
          '_quiet_sleep_armed': lambda: False,
          '_astra_silent_note': lambda *a, **k: None, 'log': types.SimpleNamespace(info=print, warning=print),
          'time': __import__('time'),
          'commissioning': types.SimpleNamespace(allowed=lambda k: True),
          'waking_mind': types.SimpleNamespace(is_asleep=lambda: False),
          'discord_voice_choice': types.SimpleNamespace(
              owner_invite_on=lambda: False, view=lambda: {}, ChoiceStateError=Exception)}
    exec(textwrap.dedent(src), ns)
    return ns['available']


def _arch(monkeypatch):
    class _A:
        _model = None

        @classmethod
        def instance(cls):
            return cls
    monkeypatch.setitem(sys.modules, 'local_architect', types.SimpleNamespace(LocalArchitect=_A))


def test_solo_turn_gate_opens_when_vram_cannot_be_read(monkeypatch):
    _fake_torch(monkeypatch, False)
    _arch(monkeypatch)
    assert _available(monkeypatch)() is True


def test_solo_turn_gate_still_blocks_on_real_low_vram(monkeypatch):
    _fake_torch(monkeypatch, True)
    _arch(monkeypatch)
    assert _available(monkeypatch)() is False


def test_solo_turn_gate_switch_zero_blocks_again(monkeypatch):
    _fake_torch(monkeypatch, False)
    _arch(monkeypatch)
    monkeypatch.setenv('ASTRA_GPU_GATE_UNMEASURABLE_OPEN', '0')
    assert _available(monkeypatch)() is False
