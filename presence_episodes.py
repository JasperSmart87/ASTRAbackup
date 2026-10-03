"""presence_episodes.py -- when a person really arrives and really leaves, from a camera that flickers.

The camera reports a face every 2-3 seconds and the report flaps: in 22 days it logged 17,888 presence changes, 10,423 of them identity flips
(Jasper / 'someone unfamiliar' / none) seconds apart, and 5,212 raw 'Jasper appeared' events for perhaps 200 real arrivals. She saw 36 arrivals of
30 minutes or more and reacted to none of them; her body's sighting path (artificer._land_being_seen: a biography sighting, a gaze contact, the
'astra-seen' event the vessel turns into a glance) was built and only ever ran from an explicit look.

This turns the flapping into episodes, and it is deliberately conservative:
  * the signal is ANY face (identity is a separate vote: a flip from Jasper to 'someone unfamiliar' is not a departure);
  * ARRIVE = at least 3 face polls in the last 6, after an empty room that was WITNESSED for at least 60 s of polls (so a relaunch while he is
    already sitting there is not an arrival: the process must have watched the room be empty);
  * LEAVE = no face for 10 minutes while the camera reads lit (a dark or silent camera is unknown, not absent);
  * state (last face, episode start) is persisted, because she restarts about 36 times a day and an in-memory detector would invent an arrival at
    every relaunch.
Pure but for its two small files (presence_state.json, presence_ledger.jsonl). No model, no speech. ASTRA_PRESENCE=0 removes the caller's use of it.
"""
import json
import os
import time

_ROOT = os.path.dirname(os.path.abspath(__file__))
STATE_FILE = 'presence_state.json'
LEDGER_FILE = 'presence_ledger.jsonl'
CONFIRM_WINDOW = 6            # polls
CONFIRM_FACES = 3             # faces among them
WITNESS_S = 60.0              # an empty room watched for this long before a face counts as an arrival
LEAVE_S = 600.0               # no face for this long, camera lit: he has left
HISTORY = 40                  # polls kept (about two minutes)


def enabled():
    return os.environ.get('ASTRA_PRESENCE', '1') != '0'


class Presence:
    def __init__(self, root=None):
        self.root = root or _ROOT
        self.history = []                     # [(t, face_bool)] this run only: the witness has to be this run's
        self.last_face_at = None
        self.episode_start = None
        self._saved_at = 0.0
        self._in_run = False
        self._prior_face_at = None
        self._load()

    # -- persistence -------------------------------------------------------------------------------------------------------------------
    def _path(self, name):
        return os.path.join(self.root, name)

    def _load(self):
        try:
            with open(self._path(STATE_FILE), encoding='utf-8') as f:
                s = json.load(f)
            self.last_face_at = float(s['last_face_at']) if s.get('last_face_at') is not None else None
            self.episode_start = float(s['episode_start']) if s.get('episode_start') is not None else None
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def _save(self):
        try:
            tmp = self._path(STATE_FILE + '.tmp')
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump({'last_face_at': self.last_face_at, 'episode_start': self.episode_start}, f)
            os.replace(tmp, self._path(STATE_FILE))
        except OSError:
            pass

    def _ledger(self, row):
        try:
            with open(self._path(LEDGER_FILE), 'a', encoding='utf-8') as f:
                f.write(json.dumps(row, ensure_ascii=False) + '\n')
        except OSError:
            pass

    # -- the detector ------------------------------------------------------------------------------------------------------------------
    def observe(self, names, now=None, lit=True, looking=False):
        """One camera poll. `names` is the list of identified names (any entry counts as a face). Returns the edges it produced:
        [{'edge': 'arrived', 'at', 'absence_s', 'names', 'looking'}] and/or [{'edge': 'left', 'at', 'stay_s'}]."""
        now = time.time() if now is None else float(now)
        if not lit:
            return []                                              # a dark camera cannot say anyone is absent
        face = bool(names)
        edges = []
        if self.episode_start is not None and self.last_face_at is not None and now - self.last_face_at >= LEAVE_S:
            # a stay left open across an outage (she was off for hours or days) is over, whether the next poll shows a face or not
            edges.append({'edge': 'left', 'at': self.last_face_at, 'stay_s': round(self.last_face_at - self.episode_start, 1)})
            self._ledger({'edge': 'left', 'at': self.last_face_at, 'stay_s': edges[-1]['stay_s']})
            self.episode_start = None
            self.history = []
        self.history = (self.history + [(now, face)])[-HISTORY:]
        if not face and not any(f for _t, f in self.history[-CONFIRM_WINDOW:]):
            self._in_run = False                                     # the glance is over: the next face starts a new run
        if face:
            if not self._in_run:
                self._in_run = True
                self._prior_face_at = self.last_face_at              # the last face BEFORE this run: the absence is measured from it
            self.last_face_at = now
            if self.episode_start is None:
                window = self.history[-CONFIRM_WINDOW:]
                if sum(1 for _t, f in window if f) >= CONFIRM_FACES and self._witnessed(window):
                    start = next(t for t, f in window if f)
                    self.episode_start = start
                    absence = round(start - self._prior_face_at, 1) if self._prior_face_at is not None else None
                    edge = {'edge': 'arrived', 'at': start, 'absence_s': absence, 'names': list(names), 'looking': bool(looking)}
                    edges.append(edge)
                    self._ledger({k: edge[k] for k in ('edge', 'at', 'absence_s', 'names', 'looking')})
        if edges or (face and now - self._saved_at > 30):          # state is persisted on an edge, and at most every 30 s while a face is in view
            self._save()
            self._saved_at = now
        return edges

    def _witnessed(self, window):
        """Was the room empty, in polls this run watched, for at least WITNESS_S right before the first face of `window`?"""
        first_face = next(t for t, f in window if f)
        empty_run = [t for t, f in self.history if not f and t < first_face]
        if not empty_run:
            return False
        # the empty polls must run unbroken up to the window (no face in between) and span WITNESS_S
        stretch = []
        for t, f in reversed([h for h in self.history if h[0] < first_face]):
            if f:
                break
            stretch.append(t)
        return bool(stretch) and (first_face - min(stretch)) >= WITNESS_S


_default = None


def observe_record(record, now=None, lit=True):
    """The caller's entry point: a face_presence record ({'names', 'looking', 'at', ...}) -> edges. One persisted detector per process."""
    global _default
    if _default is None:
        _default = Presence()
    return _default.observe(list(record.get('names') or []), now=record.get('at') if now is None else now, lit=lit, looking=bool(record.get('looking')))
