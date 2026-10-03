"""Bounded capture buffer. Captured frames are not necessarily interpreted frames."""
from collections import deque
import threading
import base64
import io


def _signature(encoded):
    try:
        from PIL import Image
        with Image.open(io.BytesIO(base64.b64decode(encoded))) as image:
            return bytes(image.convert('RGB').resize((24, 14)).tobytes())
    except (ValueError, OSError):
        return None


def _distance(a, b):
    if a is None or b is None:
        return 0.0
    return sum(abs(x-y) for x,y in zip(a,b))/(len(a)*255)

class FrameSequence:
    def __init__(self, capacity=450):
        self.frames=deque(maxlen=capacity)
        self.lock=threading.Lock()
        self.key=None
        self.dropped=0

    def add(self, shot, session):
        key=(session,shot.get('title'))
        with self.lock:
            if key != self.key:
                self.frames.clear();self.dropped=0;self.key=key
            if not shot.get('ok') or not shot.get('b64'):
                return
            if len(self.frames)==self.frames.maxlen:self.dropped+=1
            self.frames.append({'b64':shot['b64'],'at':shot['captured_at'],
                                '_signature':_signature(shot['b64'])})

    def take(self, session, title):
        with self.lock:
            if self.key!=(session,title) or not self.frames:return {}
            frames=list(self.frames);self.frames.clear()
            indexes=set([0,len(frames)//2,len(frames)-1])
            # A short cut can fall between all three temporal samples. Keep
            # up to two visually distinct states as well, without another
            # inference for each nearly identical capture.
            while len(indexes) < min(5, len(frames)):
                candidates = [(min(_distance(frame['_signature'],frames[j]['_signature'])
                                   for j in indexes), i)
                              for i,frame in enumerate(frames) if i not in indexes]
                distance, index = max(candidates, default=(0,0))
                if distance < .008: break
                indexes.add(index)
            selected=[{k:v for k,v in frames[i].items() if k != '_signature'}
                      for i in sorted(indexes)]
            result={'frames':selected,'captured_frames':len(frames),
                    'selected_frames':len(selected),'selection':'temporal_and_visual_change',
                    'discarded_frames':self.dropped,'start':frames[0]['at'],'end':frames[-1]['at']}
            self.dropped=0
            return result

buffer=FrameSequence()


def finish(session, title, art):
    """Persist the unprocessed ending before returning from Stop Watch."""
    import uuid
    import watch_timeline
    clip=buffer.take(session,title)
    if not clip: return False
    job=uuid.uuid4().hex
    pending=watch_timeline.append(session,{'kind':'visual_pending','job_id':job,
        'at':clip['start'],'end':clip['end'],'title':title,
        'reason':'The final captured frames are awaiting description.'},clip['frames'])
    def process():
        try:
            if art is None: raise RuntimeError('Vision is unavailable')
            import watch_observation
            shot={'ok':True,'title':title,'b64':clip['frames'][-1]['b64'],
                  'captured_at':clip['end'],'sequence':clip}
            watch_observation.describe(art,shot,session_id=session)
        except Exception:
            watch_timeline.append(session,{'kind':'gap','at':clip['start'],'end':clip['end'],
                'reason':'The ending frames were saved but could not be described.',
                'frames':pending['frames']})
        finally:
            watch_timeline.append(session,{'kind':'visual_complete','job_id':job,'at':clip['end']})
    threading.Thread(target=process,daemon=True,name='watch-save-ending').start()
    return True
