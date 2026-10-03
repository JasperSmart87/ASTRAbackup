import threading
from types import SimpleNamespace
from unittest.mock import Mock
import numpy as np
import pytest
from watch_asr import RollingWatchASR


def decoder():
    model=Mock()
    def transcribe(audio,**kwargs):
        words=[SimpleNamespace(word=' old',end=1),SimpleNamespace(word=' new',end=len(audio)/16000)]
        return [SimpleNamespace(words=words)],None
    model.transcribe.side_effect=transcribe
    ears=SimpleNamespace(model=model,_stt_lock=threading.Lock(),transcribe_pcm=Mock(return_value='fallback'))
    return RollingWatchASR(ears),model


def decode(worker,start,end,*,capture_id='one',pid=1,epoch=None):
    pcm=np.arange(round(start*16000),round(end*16000),dtype=np.float32)
    return worker.transcribe_watch_pcm(pcm,rate=16000,captured_at=100+end,
        source={'pid':pid},source_changed_at=epoch,
        capture={'id':capture_id,'rate':16000,'start':round(start*16000),'end':round(end*16000)})


def test_contiguous_audio_is_spliced_once_and_old_words_are_not_repeated():
    worker,model=decoder()
    assert decode(worker,0,4)=='old new'
    assert decode(worker,3.65,7.65)=='new'
    combined=model.transcribe.call_args.args[0]
    np.testing.assert_array_equal(combined,np.arange(122400,dtype=np.float32))
    assert decode(worker,7.3,11.3)=='new'
    combined=model.transcribe.call_args.args[0]
    assert len(combined)==8*16000
    assert combined[-1]==11.3*16000-1


@pytest.mark.parametrize('change',[{'start':4.1,'end':8.1}, {'capture_id':'two'}, {'pid':2}, {'epoch':104}])
def test_gap_reconnect_process_or_title_change_discards_context(change):
    worker,model=decoder()
    decode(worker,0,4)
    args={'start':4,'end':8,**change}
    assert decode(worker,**args)=='old new'
    assert len(model.transcribe.call_args.args[0])==4*16000


def test_clip_crossing_title_change_cannot_seed_new_context():
    worker,model=decoder()
    decode(worker,0,4)
    decode(worker,3.65,7.65,epoch=105)
    assert worker.audio is None
    decode(worker,7.3,11.3,epoch=105)
    assert len(model.transcribe.call_args.args[0])==4*16000


def test_missing_metadata_uses_original_decoder_and_clears_context():
    worker,model=decoder()
    decode(worker,0,4)
    assert worker.transcribe_watch_pcm(np.zeros(16000),rate=16000,captured_at=105,source={})=='fallback'
    assert worker.audio is None
    worker.ears.transcribe_pcm.assert_called_once()


def test_decoder_inserts_boundaries_when_word_tokens_have_no_leading_spaces():
    model = Mock()
    model.transcribe.return_value = (
        [SimpleNamespace(words=[
            SimpleNamespace(word='hello', end=1.0),
            SimpleNamespace(word='world', end=2.0),
        ])],
        None,
    )
    ears = SimpleNamespace(
        model=model,
        _stt_lock=threading.Lock(),
        transcribe_pcm=Mock(return_value='fallback'),
    )
    worker = RollingWatchASR(ears)
    result = decode(worker, 0, 4)
    assert result == 'hello world'
