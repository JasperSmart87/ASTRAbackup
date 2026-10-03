import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock
import wave
import pytest
import piper_runtime as runtime


def test_resident_voice_only_handles_installed_cli(monkeypatch):
    monkeypatch.delenv('ASTRA_PIPER_RESIDENT',raising=False)
    command=[str(Path(sys.executable).parent/'piper.exe')]
    assert runtime.supports(command)
    assert not runtime.supports(['C:/custom-voice/piper.exe'])
    monkeypatch.setenv('ASTRA_PIPER_RESIDENT','0')
    assert not runtime.supports(command)


def test_preserves_voice_tone_settings():
    model,config,settings=runtime.settings(['piper','--model','voice.onnx','--config','voice.json',
        '--length_scale','1.08','--noise_scale','0.55','--noise_w','0.4'])
    assert model.name=='voice.onnx' and config.name=='voice.json'
    assert settings=={'length_scale':1.08,'noise_scale':.55,'noise_w_scale':.4}
    with pytest.raises(ValueError):
        runtime.settings(['piper','--model','voice.onnx','--unknown','1'])


def test_render_reuses_voice_and_removes_failed_output(tmp_path,monkeypatch):
    model=tmp_path/'voice.onnx';model.write_bytes(b'model')
    config=tmp_path/'voice.json';config.write_text('{}')
    voice=Mock()
    voice.config=SimpleNamespace(sample_rate=22050)
    def synthesize(text,wav,syn_config):
        wav.setparams((1,2,22050,0,'NONE','not compressed'))
        wav.writeframes(b'\0\0'*400)
    voice.synthesize_wav.side_effect=synthesize
    build=Mock(return_value=voice); session=Mock()
    monkeypatch.setitem(sys.modules,'piper',SimpleNamespace(PiperVoice=build,SynthesisConfig=lambda **kw:kw))
    monkeypatch.setitem(sys.modules,'piper.config',SimpleNamespace(PiperConfig=SimpleNamespace(from_dict=lambda v:v)))
    monkeypatch.setitem(sys.modules,'onnxruntime',SimpleNamespace(InferenceSession=session,SessionOptions=Mock))
    monkeypatch.setattr(runtime,'_voice',None);monkeypatch.setattr(runtime,'_key',None)
    command=['piper','--model',str(model),'--config',str(config)]
    output=tmp_path/'out.wav'
    assert runtime.render(command,'First sentence.',output)
    assert runtime.render(command,'Second sentence.',output)
    assert session.call_count==1
    assert session.call_args.kwargs['providers']==['CPUExecutionProvider']
    voice.synthesize_wav.side_effect=RuntimeError('render failed')
    with pytest.raises(RuntimeError):runtime.render(command,'Third sentence.',output)
    assert not output.exists()


def test_mouth_failed_cli_does_not_accept_partial_audio(tmp_path,monkeypatch):
    import mouth
    obj=mouth.AstraMouth.__new__(mouth.AstraMouth)
    obj.output_file=str(tmp_path/'out.wav')
    obj._base_cmd=lambda:['custom-piper']
    Path(obj.output_file).write_bytes(b'old audio')
    proc=Mock(returncode=1)
    def communicate(**kwargs):Path(obj.output_file).write_bytes(b'partial audio')
    proc.communicate.side_effect=communicate
    monkeypatch.setattr(mouth.subprocess,'Popen',Mock(return_value=proc))
    assert not obj._speak_file('New words.')
    assert not Path(obj.output_file).exists()
