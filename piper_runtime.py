"""Reuse the installed Piper voice on CPU, with the same synthesis settings."""
import json
import os
from pathlib import Path
import sys
import threading
import wave

_lock = threading.Lock()
_voice = None
_key = None


def supports(command):
    executable = Path(command[0]).resolve()
    scripts = Path(sys.executable).resolve().parent
    return (os.environ.get('ASTRA_PIPER_RESIDENT', '1') != '0'
            and executable in (scripts/'piper.exe', scripts/'piper'))


def settings(command):
    """Translate only the settings Astra supplies; unknown flags keep the CLI."""
    names = {'--length_scale':'length_scale', '--noise_scale':'noise_scale',
             '--noise_w':'noise_w_scale', '--noise_w_scale':'noise_w_scale'}
    paths, synthesis = {}, {}
    if len(command) % 2 != 1:
        raise ValueError('Piper options must be flag/value pairs.')
    for flag, value in zip(command[1::2], command[2::2]):
        if flag in ('--model', '--config'):
            paths[flag] = value
        elif flag in names:
            synthesis[names[flag]] = float(value)
        else:
            raise ValueError('Unsupported resident Piper option: '+flag)
    model = Path(paths['--model']).resolve()
    config = Path(paths.get('--config', str(model)+'.json')).resolve()
    return model, config, synthesis


def _load(command):
    global _voice, _key
    from piper import PiperVoice
    from piper.config import PiperConfig
    import onnxruntime as ort
    model, config, synthesis = settings(command)
    key = tuple((str(path), path.stat().st_mtime_ns, path.stat().st_size) for path in (model, config))
    if _voice is None or key != _key:
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        options.add_session_config_entry('session.intra_op.allow_spinning', '0')
        options.add_session_config_entry('session.inter_op.allow_spinning', '0')
        voice = PiperVoice(
            session=ort.InferenceSession(str(model), sess_options=options,
                                        providers=['CPUExecutionProvider']),
            config=PiperConfig.from_dict(json.loads(config.read_text(encoding='utf-8'))))
        _voice, _key = voice, key
    return synthesis


def warm(command):
    with _lock:
        _load(command)
        _voice.phonemize('a')


def render(command, text, output):
    """Render a complete fresh WAV. Errors leave no partially written output."""
    from piper import SynthesisConfig
    with _lock:
        try:
            synthesis = _load(command)
            with wave.open(str(output), 'wb') as wav:
                wav.setparams((1, 2, _voice.config.sample_rate, 0, 'NONE', 'not compressed'))
                _voice.synthesize_wav(text, wav, syn_config=SynthesisConfig(**synthesis))
            with wave.open(str(output), 'rb') as wav:
                if not wav.getnframes():
                    raise ValueError('Piper produced no audio frames.')
        except Exception:
            Path(output).unlink(missing_ok=True)
            raise
    return True
