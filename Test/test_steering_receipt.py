"""Layer1 receipt comes from the actual returned prompt, with no device load."""
import pytest

@pytest.mark.parametrize('mode,profile', [('repair','repair'), ('record','record_experiment'),
                                        ('unrecognized','default')])
def test_default_prompt_layer_records_actual_injection_without_loading_model(tmp_path, monkeypatch, mode, profile):
    import steering_engine as module
    monkeypatch.setattr(module, '_STEERING_STATE_PATH', str(tmp_path / 'toggle.json'))
    monkeypatch.delenv('ASTRA_REPENG_FORCE', raising=False)
    monkeypatch.delenv('ASTRA_REPENG_PROBE', raising=False)
    monkeypatch.setattr(module._time, 'time', lambda: 1234.0)
    engine = module.SteeringEngine(mode_fn=lambda: mode)
    monkeypatch.setattr(engine, '_ensure_repeng', lambda: pytest.fail('Layer2 must not load'))
    text = engine.get_injection([], 'Fixture project', 3)
    assert text and 'Step 3' in text and 'Fixture project' in text
    assert engine._last_injection == text
    assert engine._last_profile == profile
    assert engine._last_injection_at == 1234.0
    assert engine._repeng is None and not engine._repeng_attempted
    assert not (tmp_path / 'toggle.json').exists()
    assert engine.get_injection([text], 'Fixture project', 4) is None
    assert engine._last_injection_at == 1234.0

def test_disabled_steering_does_not_mint_an_injection_receipt(tmp_path, monkeypatch):
    import steering_engine as module
    path = tmp_path / 'toggle.json'
    path.write_text('{"enabled": false}', encoding='utf-8')
    monkeypatch.setattr(module, '_STEERING_STATE_PATH', str(path))
    engine = module.SteeringEngine()
    assert engine.get_injection([], 'Fixture project', 1) is None
    assert engine._last_injection is None
    assert engine._last_profile is None
    assert engine._last_injection_at is None
