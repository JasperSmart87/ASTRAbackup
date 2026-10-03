"""Fixed diagnostic stories. They never become Astra's personal memories."""
import base64
import io
import time
import uuid


def run(brain, case):
    import gpu_slot
    if case=='narrative_reasoner':
        from pathlib import Path
        from types import SimpleNamespace
        from local_architect import LocalArchitect
        with gpu_slot.foreground(), gpu_slot.hold('architect') as acquired:
            if not acquired: raise RuntimeError('GPU busy')
            from local_vision import LocalVision
            # The vision wrapper may hold the same resident weights. Release
            # that borrowed reference before unloading the text wrapper.
            if LocalVision._instance is not None:
                LocalVision._instance._free()
            LocalArchitect.instance().unload()
            alternate=LocalArchitect(str(Path(__file__).parent/'models'/'ministral-3-3b-reasoning-bf16'))
            class Adapter:
                def query(self,prompt,system='',temp=0,max_tokens=256,**kwargs):
                    return alternate.generate([{'role':'system','content':system},
                        {'role':'user','content':prompt}],temp=temp,max_tokens=max_tokens,reasoning_tokens=512)
            try:
                result=run(SimpleNamespace(llm=Adapter(),artificer=brain.artificer),'narrative_long')
                result.update(case=case,model='local ministral-3-3b-reasoning-bf16 (diagnostic only)')
                return result
            finally:
                alternate.unload()
    import memory_agent
    import watch_narrative
    import watch_timeline
    import watch_observation
    started = time.monotonic()
    sid = 'validation-'+uuid.uuid4().hex
    rows = []
    def dialogue(at, text):
        rows.append({'kind':'audio','audio_kind':'transcript','at':at,'text':text})
    questions = []
    if case == 'narrative_long':
        dialogue(0,'A courier in a red coat promises to take a brass key to the lighthouse before sunset. The keeper needs it to turn on the lamp.')
        for i in range(1,51):
            dialogue(i*10, 'The travellers walk along the coast. Waves hit the rocks. They talk about the cold wind and distant clouds. '+
                     'The road continues past fields and stone walls. The sky is grey. '*3)
        rows[25]['text'] = 'At the bridge, a guard says the brass key is missing and accuses the visitor. The courier finds the key inside a flour jar in the bakery and takes it back.'
        dialogue(520,'The bridge has collapsed, so the courier decides to go by boat instead. The boat reaches the lighthouse before sunset.')
        dialogue(530,'The keeper unlocks the lamp with the brass key. The light comes on. The guard admits the visitor never stole the key and apologises.')
        questions = [('Where was the brass key found in the video, and was the visitor guilty?',
                      'In the bakery flour jar; the visitor was wrongly accused.'),
                     ('Why did the courier use a boat in the video, and did the original task succeed?',
                      'The bridge collapsed; the key reached the keeper before sunset and the lamp was lit.'),
                     ('Summarise the video from goal through obstacle to outcome in four sentences.',
                      'Deliver key to light lamp; wrongful theft accusation resolved; collapsed bridge forces boat; lamp lit and apology.')]
    elif case == 'narrative_reversal':
        dialogue(0,'The woman in red says: I plan to burn this sealed letter so nobody reads it.')
        rows.append({'kind':'visual_sequence','at':1,'text':'Frame 1 at +0.00s: A woman in red holds an intact sealed envelope near an unlit fireplace.'})
        dialogue(6,'The woman in red says: No, I changed my mind. I will keep the letter in the drawer.')
        rows.append({'kind':'visual_sequence','at':8,'text':'Frame 1 at +0.00s: The woman in red places the intact envelope into a drawer and closes it.'})
        dialogue(10,'A man in blue enters and says: I heard you burned it. She answers: That is wrong. It is still in the drawer.')
        questions = [('Did she burn the letter in the video? Explain the change and the last supported state.',
                      'No: initial plan changed; intact letter put in drawer; later accusation contradicted.'),
                     ('Who put the letter away in the video, and did the man witness it?',
                      'The woman in red; man enters later, no evidence he witnessed it.')]
    elif case == 'narrative_asr':
        import json
        from pathlib import Path
        decoded=json.loads((Path(__file__).parent/'work/narrative-improvement/asr.json').read_text(encoding='utf-8'))
        for i,record in enumerate(decoded):
            dialogue(i*30,record['hypothesis'])
        questions=[('Who moved the red block in the video?',
                    'Unknown; block changed position but movement was not seen.'),
                   ('Were the filter claims independently verified in the video?',
                    'No; company claim only, independent tests have not happened.'),
                   ('How long did the train journey take in the video?',
                    'Unknown; twelve seconds is between arrivals, not journey duration.')]
    elif case == 'narrative_roles':
        dialogue(0,'A gardener wants to recover a ball from a tree and asks a neighbour for a ladder. The neighbour leaves the ladder beside the shed.')
        dialogue(7,'A delivery driver borrows the shed key from the neighbour. The gardener does not take the key.')
        dialogue(15,'A storm damages the ladder. The gardener changes plans and uses a long pole to recover the ball.')
        dialogue(24,'The delivery driver gives the shed key to a child and asks the child to return it. The child returns the key to the neighbour.')
        dialogue(32,'The gardener has recovered the ball. The neighbour has the shed key again, but the ladder remains damaged.')
        questions=[('Tell me the story in the video, including who returned the key and what changed after the storm.',
                    'Gardener wanted ball and borrowed ladder; storm damaged ladder; pole recovered ball; driver passed key to child; child returned it to neighbour.'),
                   ('Who returned the shed key in the video? Did the gardener use it?',
                    'Child returned key to neighbour; gardener explicitly did not take key.'),
                   ('What remained unresolved at the end of the video?',
                    'Ladder remains damaged; ball recovered and key returned.')]
    elif case == 'narrative_parallel':
        dialogue(0,'In a kitchen, a cook asks an assistant to fetch flour so they can bake bread.')
        dialogue(5,'The scene cuts to a garage. A cyclist lends a red toolbox to a mechanic to repair a flat tyre.')
        dialogue(12,'Back in the kitchen, the assistant returns empty-handed. The flour was ruined by a leak. The cook decides to make rice instead of bread.')
        dialogue(20,'In the garage, the mechanic finishes repairing the tyre and returns the red toolbox. The cyclist rides away.')
        dialogue(27,'Back in the kitchen, the cook serves rice. The assistant thanks the cook.')
        questions=[('Who changed the meal in the video, why, and what was served?',
                    'Cook changed bread to rice because flour was ruined by leak; rice served.'),
                   ('Who repaired the bicycle in the video? Did the cook help with that repair?',
                    'Mechanic repaired it; no evidence the cook helped, separate kitchen story.'),
                   ('Did the assistant bring flour back in the video?',
                    'No, returned empty-handed because flour was ruined.')]
    elif case == 'narrative_gap':
        dialogue(0,'The cyclist says: I will cross the river using the old bridge.')
        rows.append({'kind':'gap','at':3,'end':80,'reason':'No video or audio captured during this interval.'})
        rows.append({'kind':'visual_sequence','at':81,'text':'Frame 1 at +0.00s: The cyclist stands on the far bank next to a bicycle.'})
        questions = [('How did the cyclist cross the river in the video?',
                      'Unknown: a plan to use bridge, then unobserved interval, then far bank. No proof of route.')]
    elif case in ('narrative_visual','narrative_transfer'):
        from PIL import Image, ImageDraw
        from screen_eyes import ScreenEyes
        import numpy as np
        frames = []
        # Simple illustrated transfer with stable shirt colours and no captions.
        for i, owner in enumerate(('red','table','blue','gone')):
            image = Image.new('RGB',(512,320),'white'); draw=ImageDraw.Draw(image)
            draw.rectangle((0,290,512,320),fill='#dddddd')
            draw.rectangle((210,185,310,198),fill='#895129')
            for x in (220,300): draw.rectangle((x,198,x+6,290),fill='#895129')
            for color,x in [('red',85)]+([] if owner=='gone' else [('blue',420)]):
                draw.ellipse((x-20,55,x+20,95),fill='#e7b88b',outline='black',width=2)
                draw.rectangle((x-25,98,x+25,190),fill=color,outline='black',width=2)
                draw.line((x-13,190,x-13,287),fill='black',width=10)
                draw.line((x+13,190,x+13,287),fill='black',width=10)
                draw.line((x-25,112,x-40,180),fill='black',width=7)
                draw.line((x+25,112,x+40,180),fill='black',width=7)
            if owner!='gone':
                x={'red':85,'table':260,'blue':420}[owner]
                y=160 if owner=='table' else 157
                if case=='narrative_transfer' and owner in ('red','blue'):
                    x=145 if owner=='red' else 360
                    start=110 if owner=='red' else 395
                    end=x-29 if owner=='red' else x+29
                    draw.line((start,120,end,165),fill='black',width=7)
                    draw.ellipse((end-5,159,end+5,169),fill='#e7b88b',outline='black')
                draw.rectangle((x-29,y-25,x+29,y+23),fill='#ffd000',outline='black',width=3)
                draw.line((x,y-25,x,y+23),fill='#ad7900',width=4)
            eyes=ScreenEyes(grabber=lambda image=image:np.array(image))
            shot=eyes.snap_view(still_mean_bar=-1,encode=True,detail=False)
            frames.append({'b64':shot['b64'],'at':i*8.0})
        shot={'ok':True,'title':'Unlabelled illustrated story','b64':frames[-1]['b64'],
              'captured_at':24.,'sequence':{'frames':frames,'start':0.,'end':24.,
              'captured_frames':4,'discarded_frames':0}}
        with gpu_slot.foreground():
            caption=watch_observation.describe(brain.artificer,shot,sid)
        rows=watch_timeline.all_events(sid)
        questions=[('Describe the parcel sequence in the video. Who has it first and last, and what is visible at the end?',
                    'Red-shirted person first; table; blue-shirted person; blue and parcel absent at end, red remains. No destination established.')]
    else:
        raise ValueError('Unknown narrative check')
    if case not in ('narrative_visual','narrative_transfer'):
        for row in rows: watch_timeline.append(sid,row)
    results=[]
    for question,expected in questions:
        evidence=watch_narrative.build(watch_timeline.all_events(sid),question)
        evidence['session_id']=sid
        with gpu_slot.foreground():
            evidence=watch_narrative.reinspect(brain.llm,evidence,question)
            answer=memory_agent.reply(brain.llm,question,{},[],[],watch_evidence=evidence)
        results.append({'question':question,'expected':expected,'answer':answer,
                        'coverage':evidence['coverage'],'frame_rechecks':evidence.get('frame_rechecks',[])})
    return {'case':case,'session_id':sid,'elapsed_s':round(time.monotonic()-started,1),
            'input_kind':('real model vision on generated illustrations' if case in ('narrative_visual','narrative_transfer') else
                          'synthesized speech through production segmentation and local ASR' if case=='narrative_asr' else 'recorded-text fixture (not an audio recognition test)'),
            'observations':[r.get('text') for r in rows if r.get('kind')=='visual_sequence'],
            'results':results}
