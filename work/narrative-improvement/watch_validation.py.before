"""Local, read-only model checks. Synthetic fixtures are never personal memories."""
import base64
import io
import time
import uuid
from types import SimpleNamespace


def run(brain,case='fixture'):
    import gpu_slot
    import watch_observation
    import importlib
    importlib.reload(watch_observation)
    import watch_memory
    import watch_timeline
    import memory_agent
    alternate=case.startswith('qwen_')
    case=case.removeprefix('qwen_')
    art=brain.artificer
    if alternate:
        from pathlib import Path
        from local_vision import LocalVision
        vision=LocalVision(str(Path(__file__).parent/'models'/'qwen3-vl-2b-instruct'))
        art=SimpleNamespace(llm=SimpleNamespace(vision=vision.describe))
    started=time.monotonic()
    with gpu_slot.foreground():
        if case in ('fixture','reverse','still'):
            from PIL import Image, ImageDraw
            from screen_eyes import ScreenEyes
            import numpy as np
            frames=[]
            states=[('red',80),('red',256),('blue',432)]
            if case=='reverse':states=list(reversed(states))
            if case=='still':states=[('red',256)]*3
            for i,(color,x) in enumerate(states):
                img=Image.new('RGB',(512,288),'white')
                ImageDraw.Draw(img).ellipse((x-35,109,x+35,179),fill=color)
                eyes=ScreenEyes(grabber=lambda img=img:np.array(img))
                shot=eyes.snap_view(still_mean_bar=-1,encode=True,detail=False)
                frames.append({'b64':shot['b64'],'at':100.0+i})
            sid='validation-'+uuid.uuid4().hex
            shot={'ok':True,'b64':frames[-1]['b64'],'captured_at':102.,'title':'Unlabelled validation frames',
                  'sequence':{'frames':frames,'start':100.,'end':102.,'captured_frames':3,'discarded_frames':0}}
            caption=watch_observation.describe(art,shot,sid)
            evidence=watch_timeline.read(sid)
            expected='First a red circle at left, then a red circle at centre, finally a blue circle at right.'
            if case=='reverse':expected='First blue at right, then red at centre, finally red at left; constant height.'
            if case=='still':expected='A red circle remains at the centre in all three frames; no movement or colour change.'
            question='Describe the saved sequence in order in three short sentences. What changed and what stayed the same?'
        else:
            latest=watch_memory.events(1)
            if not latest:raise ValueError('No saved watch session')
            sid=latest[0]['id'];caption=None;expected=None
            rows=watch_timeline.all_events(sid)
            evidence={'active':False,'session_id':sid,'title':latest[0].get('title'),
                      'saved_events':[{'kind':r.get('kind'),'at':r.get('at'),'text':r.get('text','')[:700]}
                                      for r in rows if r.get('kind')=='visual_sequence' or
                                      (r.get('kind')=='audio' and r.get('audio_kind')=='transcript')],
                      'guidance':'Saved sampled observations and automatic transcripts. Describe the recorded events, not clothing inventories. Claims from dialogue are story content, not verified facts.'}
            question='Tell me what happened in the saved video, from beginning through middle to end, in at most four short sentences. Say what the records do not establish.'
        response=memory_agent.reply(brain.llm,question,{},[],[],watch_evidence=evidence)
        return {'case':case,'alternate_qwen':alternate,'session_id':sid,'expected':expected,'caption':caption,
                'recall':response,'elapsed_s':round(time.monotonic()-started,1),
                'saved_events':evidence.get('total_events',len(evidence.get('saved_events',[])))}
