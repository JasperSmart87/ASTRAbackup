"""build 80 (staged_portrait80): consent for a portrait.  Synthetic only: no camera, no model server, no Astra process.
The face finder and the camera are injected (env['detect'], env['frame_view']); her model is a stub."""
from pathlib import Path
import io
import json
import os
import sys
import time
import hashlib

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
TREE = Path(os.environ.get("WR_P80_TREE", ROOT.parent / "live"))
for p in (str(TREE), str(ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)
sys.path.insert(0, str(ROOT))     # ROOT first: the staged modules win over a same-named live one

import consent_core as core  # noqa: E402
import portrait_consent as pc  # noqa: E402
import people  # noqa: E402

SW = "ASTRA_PORTRAIT_CONSENT"
STRONG = "assumed, by sight"
H, W = 480, 640


# ------------------------------------------------------------------ fixtures


def _book():
    base = {"first_met": 1.0, "last_seen": 0.0, "sightings": 0, "last_spoke": 0.0, "facts": [], "last_conversation": None}
    return {
        "Jasper": dict(base, person_id="jasper-0001", kind="person"),
        "Sam": dict(base, person_id="sam-0001", aliases=["Samuel"]),
        "Sammy": {"name": "Sammy", "same_as": "Sam", "kind": "person"},
        "Alex": dict(base, person_id="alex-0001"),
        "Claude": dict(base, person_id="claude-0001", kind="agent"),
        "Mia": dict(base, person_id="mia-00001", kind="discord", platform_ids={"discord": "123456789"}),
        "Nia": dict(base),                                    # no person_id yet
        "Astra": dict(base, person_id="astra-0001", kind="self"),
    }


@pytest.fixture(autouse=True)
def world(tmp_path, monkeypatch):
    store = tmp_path / "people.json"
    store.write_text(json.dumps(_book()), encoding="utf-8")
    pdir = tmp_path / "people"
    pdir.mkdir()
    monkeypatch.setattr(people, "STATE_PATH", str(store))
    monkeypatch.setenv("ASTRA_PEOPLE_STORE", str(store))
    monkeypatch.setenv("ASTRA_PEOPLE_DIR", str(pdir))
    monkeypatch.delenv("ASTRA_PEOPLE_FOLDERS", raising=False)
    monkeypatch.setenv(SW, "1")
    core._TURNS.clear()
    yield tmp_path


def folder(name):
    return Path(core.find_person(name)["dir"])


def ledger(name, ev=None):
    rows = core.events(core.find_person(name), "portrait")
    return [r for r in rows if ev is None or r["ev"] == ev]


class Cam:
    """A camera that shows a scripted scene.  Faces are painted blocks of one colour each; a detector returns their boxes."""
    def __init__(self, *scenes):
        self.scenes = list(scenes)          # each: list of (name|None, (top,right,bottom,left), (r,g,b))
        self.i = 0
        self.by_id = {}
        self.calls = 0

    def frame_view(self):
        self.calls += 1
        scene = self.scenes[min(self.i, len(self.scenes) - 1)]
        self.i += 1
        fr = np.full((H, W, 3), 30, np.uint8)
        faces = []
        for name, box, rgb in scene:
            t, r, b, l = box
            fr[t:b, l:r] = rgb[::-1]        # BGR frame
            faces.append({"box": box, "name": name, "matched": True})
        self.by_id[id(fr)] = faces
        return {"ok": True, "frame": fr}

    def detect(self, frame):
        return self.by_id[id(frame)]

    def env(self, **kw):
        e = {"frame_view": self.frame_view, "detect": self.detect, "sleep": lambda s: None}
        e.update(kw)
        return e


ONE = [(None, (140, 360, 340, 260), (200, 120, 90))]                    # one centred face
LEFT = [(None, (140, 130, 340, 30), (200, 120, 90))]                     # one face, far left
SMALL = [(None, (230, 330, 270, 300), (200, 120, 90))]                   # centred but tiny
TWO = [(None, (140, 300, 340, 200), (200, 120, 90)), (None, (150, 560, 350, 460), (10, 220, 30))]
TWO_SAM = [("Sam", (140, 300, 340, 200), (200, 120, 90)), (None, (150, 560, 350, 460), (10, 220, 30))]
ALEX_ONLY = [("Alex", (140, 360, 340, 260), (200, 120, 90))]
NONE = []


def turn(speaker, text, now, env=None, how=STRONG, channel="web", addressed=None):
    return pc.begin_turn(text, speaker=speaker, how=how, channel=channel, addressed=addressed, env=env or {}, now=now)


def asked(speaker, now, question="May I take your picture, Sam? You can say no.", **kw):
    """She has been offered the fact and asks."""
    t = turn(speaker, "hello there", now - 30, **kw)
    t = turn(speaker, "how is your day", now - 20, **kw)
    return pc.end_turn(t, question, now=now)


# ------------------------------------------------------------------ the answer classifier

YES = [
    "yes", "Yes please", "yeah sure", "sure", "go ahead", "of course", "ok", "okay then", "fine by me", "yes, that's fine",
    "no, go ahead", "No no, go ahead", "no problem", "no worries, go ahead", "I don't mind", "I do not mind at all",
    "why not", "sure, why not", "absolutely", "you can", "you may", "please do", "sounds good", "happy to", "by all means",
    "Yes! Go for it.", "yep", "alright then", "that's fine", "I wouldn't mind", "not a problem",
]
NO = [
    "no", "no thanks", "nope", "nah", "no, I'd rather not", "I'd rather not", "I don't want you to", "please don't", "don't",
    "do not take my picture", "not really", "I'd prefer not to", "no, I don't want that", "never", "I'm not comfortable with that",
    "maybe not", "better not", "not ok", "that's not fine", "absolutely not", "definitely not", "certainly not", "no way",
    "I don't think so", "I decline",
]
SOFT_NO = ["not right now", "not now", "maybe later", "another time", "not today", "ask me later", "not just yet", "not at the moment"]
UNCLEAR = [
    "what for?", "why?", "will you keep it?", "hmm", "I'm not sure", "let me think", "I don't know", "what will you do with it?",
    "yes but don't keep it", "sure, but only if you delete it later", "ok as long as nobody else sees it", "yes, unless I look terrible",
    "maybe", "I guess so?", "how long will you keep it?", "the weather is lovely today", "", "   ",
]


@pytest.mark.parametrize("text", YES)
def test_yes(text):
    r = core.classify_rule(text, "May I take your picture?")
    assert r["answer"] == "yes", (text, r)


@pytest.mark.parametrize("text", NO)
def test_no(text):
    r = core.classify_rule(text, "May I take your picture?")
    assert r["answer"] == "no" and not r["soft"], (text, r)


@pytest.mark.parametrize("text", SOFT_NO)
def test_soft_no(text):
    r = core.classify_rule(text, "May I take your picture?")
    assert r["answer"] == "no" and r["soft"], (text, r)


@pytest.mark.parametrize("text", UNCLEAR)
def test_unclear(text):
    r = core.classify_rule(text, "May I take your picture?")
    assert r["answer"] == "unclear", (text, r)


def test_negation_pairs_the_brief_names():
    assert core.classify_rule("no, go ahead", "")["answer"] == "yes"
    assert core.classify_rule("not right now", "")["answer"] == "no"
    assert core.classify_rule("not right now", "")["soft"] is True
    assert core.classify_rule("no", "")["answer"] == "no"
    assert core.classify_rule("not fine", "")["answer"] == "no"
    assert core.classify_rule("I'm not sure", "")["answer"] == "unclear"


def test_do_you_mind_flips_the_bare_answer():
    q = "Do you mind if I take your picture?"
    assert core.classify_rule("no", q)["answer"] == "yes"
    assert core.classify_rule("not at all", q)["answer"] == "yes"
    assert core.classify_rule("yes", q)["answer"] == "unclear"           # "yes, I mind" and "yes, go on" cannot be told apart
    assert core.classify_rule("no, go ahead", q)["answer"] == "yes"
    assert core.classify_rule("yes I do mind", q)["answer"] in ("no", "unclear")
    assert core.classify_rule("yes go ahead", q)["answer"] == "yes"


def test_curly_quotes_and_missing_apostrophes():
    assert core.classify_rule("I don\u2019t want you to", "")["answer"] == "no"
    assert core.classify_rule("dont", "")["answer"] == "no"
    assert core.classify_rule("that\u2019s fine", "")["answer"] == "yes"


def llm_says(word):
    return lambda prompt, system, max_tokens: word


def test_model_prompt_is_tagged_with_its_real_limit():
    assert "[TokenLim=4]" in core.MODEL_SYSTEM and core.MODEL_TOKENS == 4
    seen = {}

    def llm(prompt, system, max_tokens):
        seen.update(prompt=prompt, system=system, max_tokens=max_tokens)
        return "YES"
    core.classify("sure", "May I take your picture?", llm)
    assert seen["max_tokens"] == 4 and "[TokenLim=4]" in seen["system"] and "May I take your picture?" in seen["prompt"]


def test_model_can_only_agree_or_add_caution():
    c = core.classify("sure", "q", llm_says("YES"))
    assert c["answer"] == "yes" and c["model"] == "yes"
    c = core.classify("sure", "q", llm_says("NO"))                       # rule yes, model no: conflict
    assert c["answer"] == "unclear"
    c = core.classify("sure", "q", llm_says("UNCLEAR"))
    assert c["answer"] == "unclear"
    c = core.classify("sure", "q", llm_says("banana"))                  # unusable model output: the rule stands
    assert c["answer"] == "yes" and c["model"] is None
    c = core.classify("sure", "q", lambda *a: (_ for _ in ()).throw(RuntimeError("down")))
    assert c["answer"] == "yes" and c["model"] is None
    c = core.classify("no", "q", llm_says("YES"))                       # a no needs no second opinion and cannot be argued away
    assert c["answer"] == "no" and c["model"] is None


def test_model_may_rescue_a_plain_unclear_but_never_through_a_negation_or_condition():
    c = core.classify("that sounds lovely, I'd be delighted", "q", llm_says("YES"))
    assert c["rule"] == "unclear" and c["answer"] == "yes" and "model" in c["how"]
    for text in ("I'm not sure but ok", "yes but not now", "I guess that's fine, if you must?", "not that I mind but only if you ask nicely"):
        c = core.classify(text, "q", llm_says("YES"))
        assert c["answer"] != "yes", (text, c)
    c = core.classify("hmm, I'd rather skip", "q", llm_says("NO"))
    assert c["answer"] == "no"


# ------------------------------------------------------------------ her request and a withdrawal

REQS = [
    "May I take your picture?", "Would you mind if I took a photo of you?", "Could I keep a portrait of you? Only if you like.",
    "Is it okay if I take your picture, Sam?", "I'd like to take a photo of you, if that's alright. Would that be okay?",
    "Do you mind if I snap a picture of you?", "Can I take a photograph of you for my notes?", "Would you be happy for me to save a selfie of you?",
]
NOT_REQS = [
    "I took a picture of the sky earlier.", "Do you like taking pictures?", "May I take a picture of the sky?",
    "What a lovely photo on the wall!", "I will take your picture now.", "Can I ask you something?", "Would you like some tea?",
    "Do you have a picture of the lake?",
]


@pytest.mark.parametrize("text", REQS)
def test_detect_request(text):
    assert core.detect_request(text, pc.SCOPE), text


@pytest.mark.parametrize("text", NOT_REQS)
def test_not_a_request(text):
    assert core.detect_request(text, pc.SCOPE) == "", text


WITHDRAW = ["Please delete my picture.", "delete my photo", "Can you remove my photo?", "I want you to erase the picture of me",
            "I don't want you to keep my picture", "I've changed my mind about the photo", "get rid of my portrait please",
            "take my picture down"]
NOT_WITHDRAW = ["Please don't delete my picture.", "don't remove my photo", "Did you delete my picture?", "Why did you remove my photo?",
                "I love my picture", "do not erase the photo", "can you take a picture of the cat?"]


@pytest.mark.parametrize("text", WITHDRAW)
def test_withdraw_detected(text):
    assert core.detect_withdrawal(text, pc.SCOPE), text


@pytest.mark.parametrize("text", NOT_WITHDRAW)
def test_not_a_withdrawal(text):
    assert not core.detect_withdrawal(text, pc.SCOPE), text


# ------------------------------------------------------------------ speaker tiers

@pytest.mark.parametrize("how,channel,tier", [
    ("assumed, by sight", "web", "strong"), ("by voice (0.71)", "voice", "strong"), ("on Discord, #general", "discord", "strong"),
    ("introduced themselves", "web", "medium"), ("explicit speaker field", "web", "medium"), ("said so", "web", "medium"),
    ("assumed, they introduced themselves earlier", "web", "weak"), ("assumed, by sight (last seen 12s ago, not in frame now)", "web", "weak"),
    ("could not tell", "web", "none"), ("", "web", "none"), ("typed at my dashboard", "web", "weak"),
])
def test_tiers(how, channel, tier):
    assert core.speaker_tier(how, channel) == tier


# ------------------------------------------------------------------ the whole flow

def test_the_offer_waits_for_a_second_turn_and_is_a_fact_not_a_script():
    t1 = turn("Sam", "hi", 1000.0)
    assert t1["fact"] is None                                  # a hello is not met with a form
    t2 = turn("Sam", "how are you?", 1010.0)
    f = t2["fact"]
    assert f.startswith("portrait: no picture of Sam yet") and "your own words" in f and len(f) <= pc.FACT_CHARS
    assert "ask" in f.lower() and "?" not in f              # a fact, not a phrase for her to say
    t3 = turn("Sam", "so", 1020.0)
    assert t3["fact"] is None                                  # offered once; not on every turn
    assert len(ledger("Sam", "offer")) == 1


def test_full_flow_yes_captures_one_face_and_records_everything():
    cam = Cam(ONE)
    req = asked("Sam", 2000.0)
    assert req and req["to"] == "Sam" and req["question"].startswith("May I take your picture") and req["channel"] == "web"
    assert req["expires_at"] == 2000.0 + pc.SCOPE.expire_s
    t = turn("Sam", "sure, go ahead", 2030.0, env=cam.env())
    assert "taken and saved" in t["fact"] or "saved just now" in t["fact"]
    path = folder("Sam") / "portrait.jpg"
    assert path.is_file()
    from PIL import Image
    im = Image.open(path)
    assert max(im.size) <= pc.MAX_EDGE and im.format == "JPEG" and not im.getexif()
    rows = ledger("Sam")
    kinds = [r["ev"] for r in rows]
    assert kinds == ["offer", "request", "answer", "outcome"]
    ans, out = rows[2], rows[3]
    assert ans["text"] == "sure, go ahead" and ans["answer"] == "yes" and ans["question"].startswith("May I take")
    assert ans["channel"] == "web" and ans["speaker_how"] == STRONG and ans["tier"] == "strong" and ans["at"] == 2030.0
    assert ans["classifier"]["rule"] == "yes"
    assert out["outcome"] == "captured" and out["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    st = pc.status("Sam", now=2031.0)
    assert st["status"] == "granted_done" and st["has_portrait"] and st["label"] == "said yes; done"
    assert [h["ev"] for h in st["history"]][-3:] == ["request", "answer", "outcome"]


def test_only_the_consenting_face_is_in_the_picture_a_bystander_is_cropped_out():
    cam = Cam(TWO_SAM)
    asked("Sam", 2000.0)
    turn("Sam", "yes", 2030.0, env=cam.env())
    from PIL import Image
    arr = np.asarray(Image.open(folder("Sam") / "portrait.jpg").convert("RGB")).astype(int)
    green = (np.abs(arr[:, :, 0] - 10) < 40) & (np.abs(arr[:, :, 1] - 220) < 40) & (np.abs(arr[:, :, 2] - 30) < 40)
    assert green.sum() == 0                                    # the other person's block never made it
    orange = (np.abs(arr[:, :, 0] - 200) < 40) & (np.abs(arr[:, :, 1] - 120) < 40)
    assert orange.sum() > 500                                  # the consenting face did


def test_a_bystander_who_would_intrude_on_the_crop_means_nothing_is_taken():
    near = [("Sam", (140, 300, 340, 200), (200, 120, 90)), (None, (150, 420, 350, 345), (10, 220, 30))]   # near Sam: the wide crop would catch them
    fr = np.full((H, W, 3), 30, np.uint8)
    faces = [{"box": b, "name": n, "matched": True} for n, b, _ in near]
    crop = pc.crop_to_face(fr, faces[0], faces)
    assert crop is not None and crop.shape[1] <= (300 - 200) + 2 * int(200 * 0.15) + 2     # shrunk to the tighter margin
    assert crop.shape[1] < (300 - 200) + 2 * int(200 * 0.45)                                # ... not the wide one
    touching = [("Sam", (140, 300, 340, 200), (0, 0, 0)), (None, (150, 330, 350, 301), (0, 0, 0))]
    faces2 = [{"box": b, "name": n, "matched": True} for n, b, _ in touching]
    assert pc.crop_to_face(fr, faces2[0], faces2) is None


# ------------------------------------------------------------------ identity and addressing

def test_someone_else_saying_yes_does_not_count():
    asked("Sam", 2000.0)
    cam = Cam(ONE)
    t = turn("Alex", "yes, go ahead", 2030.0, env=cam.env())
    assert cam.calls == 0 and not (folder("Sam") / "portrait.jpg").exists()
    assert not (folder("Alex") / "portrait.jpg").exists()
    st = pc.status("Sam", now=2031.0)
    assert st["status"] == "pending"                           # Sam's question is still open and unanswered
    assert [r["ev"] for r in ledger("Sam")] == ["offer", "request"]
    assert not any(r["ev"] == "answer" for r in ledger("Alex"))   # Alex's words are nowhere in Sam's folder


def test_an_alias_is_the_same_person():
    asked("Sam", 2000.0)
    cam = Cam(ONE)
    turn("Samuel", "yes", 2030.0, env=cam.env())               # an alias
    assert (folder("Sam") / "portrait.jpg").is_file()
    assert core.same_person("Sammy", "Sam")


@pytest.mark.parametrize("how", ["assumed, they introduced themselves earlier", "assumed, by sight (last seen 12s ago, not in frame now)",
                                 "could not tell", ""])
def test_a_weak_or_unknown_speaker_cannot_give_the_yes(how):
    asked("Sam", 2000.0)
    cam = Cam(ONE)
    t = turn("Sam", "yes go ahead", 2030.0, env=cam.env(), how=how)
    assert cam.calls == 0 and not (folder("Sam") / "portrait.jpg").exists()
    assert pc.status("Sam", now=2031.0)["status"] == "pending"
    un = ledger("Sam", "answer_unconfirmed")
    assert un and "text" not in un[0]                          # no words are kept for an answer that cannot count


def test_saying_who_they_are_in_that_message_is_enough():
    asked("Sam", 2000.0)
    cam = Cam(ONE)
    turn("Sam", "yes, it's Sam, go ahead", 2030.0, env=cam.env(), how="introduced themselves")
    assert (folder("Sam") / "portrait.jpg").is_file()


@pytest.mark.parametrize("to", ["the room", "unclear", "Alex"])
def test_a_reply_not_addressed_to_her_is_not_an_answer(to):
    asked("Sam", 2000.0)
    cam = Cam(ONE)
    turn("Sam", "yes go ahead", 2030.0, env=cam.env(), addressed=to)
    assert cam.calls == 0 and pc.status("Sam", now=2031.0)["status"] == "pending"
    assert ledger("Sam", "answer_ignored")


def test_addressed_to_her_counts():
    asked("Sam", 2000.0)
    cam = Cam(ONE)
    turn("Sam", "yes go ahead", 2030.0, env=cam.env(), addressed="me")
    assert (folder("Sam") / "portrait.jpg").is_file()


def test_a_request_that_names_another_person_is_for_that_person():
    t = turn("Sam", "hello", 1000.0)
    req = pc.end_turn(t, "Alex, may I take your picture too?", now=1001.0)
    assert req["to"] == "Alex" and ledger("Alex", "request") and not ledger("Sam", "request")
    cam = Cam(ONE)
    turn("Sam", "yes yes", 1010.0, env=cam.env())               # Sam says yes to Alex's question: nothing
    assert cam.calls == 0 and pc.status("Alex", now=1011.0)["status"] == "pending"


def test_agents_unknown_speakers_and_myself_are_never_asked():
    for name in ("Claude", "Astra", "Nobody", "", None):
        assert turn(name, "hello", 1000.0) is not None          # a handle (the switch is on) ...
        assert turn(name, "again", 1010.0)["fact"] is None       # ... but never a fact
        assert pc.end_turn(turn(name, "x", 1020.0), "May I take your picture?", now=1021.0) is None
    assert not (Path(os.environ["ASTRA_PEOPLE_DIR"]) / "claude-0001").exists()


# ------------------------------------------------------------------ the camera: multi-face, centring, honesty

def test_two_faces_nobody_matched_waits_nothing_taken_then_a_clear_frame_does():
    asked("Sam", 2000.0)
    cam = Cam(TWO, TWO, TWO, ONE)
    t = turn("Sam", "yes", 2030.0, env=cam.env(tries=3))
    assert "more than one face" in t["fact"]
    assert not (folder("Sam") / "portrait.jpg").exists()
    st = pc.status("Sam", now=2031.0)
    assert st["status"] == "granted" or st["status"] == "granted_unfulfilled" or st["label"].startswith("said yes")
    assert ledger("Sam", "outcome")[-1]["outcome"] == "ambiguous_faces"
    t = turn("Sam", "can you see me now?", 2100.0, env=cam.env())       # still inside the retry window, face is clear now
    assert (folder("Sam") / "portrait.jpg").is_file() and "saved just now" in t["fact"]
    assert [r["outcome"] for r in ledger("Sam", "outcome")] == ["ambiguous_faces", "captured"]


def test_two_faces_one_matches_her_picks_that_one():
    asked("Sam", 2000.0)
    cam = Cam(TWO_SAM)
    turn("Sam", "yes", 2030.0, env=cam.env())
    assert (folder("Sam") / "portrait.jpg").is_file()


def test_two_faces_both_matched_to_others_or_ambiguous_names_still_waits():
    asked("Sam", 2000.0)
    both_other = [("Alex", (140, 300, 340, 200), (1, 1, 1)), ("Jasper", (150, 560, 350, 460), (2, 2, 2))]
    cam = Cam(both_other)
    turn("Sam", "yes", 2030.0, env=cam.env(tries=1))
    assert not (folder("Sam") / "portrait.jpg").exists()


def test_the_one_face_is_someone_elses_so_nothing_is_taken():
    asked("Sam", 2000.0)
    cam = Cam(ALEX_ONLY)
    t = turn("Sam", "yes", 2030.0, env=cam.env())
    assert "someone else's" in t["fact"] and not (folder("Sam") / "portrait.jpg").exists()
    assert cam.calls == 1                                       # waiting would not change whose face it is


@pytest.mark.parametrize("scene,why", [(NONE, "face_not_found"), (LEFT, "off_centre"), (SMALL, "off_centre")])
def test_no_usable_face_is_reported_honestly(scene, why):
    asked("Sam", 2000.0)
    cam = Cam(scene)
    t = turn("Sam", "yes", 2030.0, env=cam.env())
    assert ledger("Sam", "outcome")[-1]["outcome"] == why and not (folder("Sam") / "portrait.jpg").exists()
    assert "nothing was saved" in t["fact"]
    assert cam.calls == pc.CAPTURE_TRIES


def test_the_yes_is_not_good_forever():
    asked("Sam", 2000.0)
    cam = Cam(NONE)
    turn("Sam", "yes", 2030.0, env=cam.env())
    cam2 = Cam(ONE)
    t = turn("Sam", "hello again", 2030.0 + pc.SCOPE.retry_s + 5, env=cam2.env())
    assert cam2.calls == 0 and not (folder("Sam") / "portrait.jpg").exists()
    assert pc.status("Sam", now=2030.0 + pc.SCOPE.retry_s + 5)["status"] == "granted_unfulfilled"


@pytest.mark.parametrize("view,detect,want", [
    ({"ok": False, "sensing": "camera_off"}, None, "camera_off"),
    ({"ok": False}, None, "camera_unavailable"),
    ({"ok": True, "frame": np.zeros((H, W, 3), np.uint8)}, lambda f: None, "face_backend_unavailable"),
])
def test_camera_states(view, detect, want):
    asked("Sam", 2000.0)
    env = {"frame_view": lambda: view, "sleep": lambda s: None}
    if detect:
        env["detect"] = detect
    turn("Sam", "yes", 2030.0, env=env)
    assert ledger("Sam", "outcome")[-1]["outcome"] == want and not (folder("Sam") / "portrait.jpg").exists()


# ------------------------------------------------------------------ no, unclear, expiry, cooldown

def test_a_no_is_respected_and_remembered_for_a_long_cooldown_unless_they_bring_it_up():
    asked("Sam", 2000.0)
    cam = Cam(ONE)
    t = turn("Sam", "no thanks", 2030.0, env=cam.env())
    assert "said no" in t["fact"] and cam.calls == 0 and not (folder("Sam") / "portrait.jpg").exists()
    st = pc.status("Sam", now=2031.0)
    assert st["status"] == "declined" and st["cooldown_until"] == 2030.0 + 90 * 86400
    for k in range(5):
        t = turn("Sam", "so, anyway %d" % k, 2100.0 + k * 3600, env=cam.env())
        assert t["fact"] is None                              # she is not even reminded
    t = turn("Sam", "so, anyway", 2030.0 + 89 * 86400, env=cam.env())
    assert t["fact"] is None
    t = turn("Sam", "so, anyway", 2030.0 + 91 * 86400, env=cam.env())
    assert t["fact"] and t["fact"].startswith("portrait: no picture of Sam yet")   # cooldown over: offered again, not before
    # they bring it up themselves: the cooldown lifts at once
    asked("Alex", 5000.0, question="May I take your picture, Alex?")
    turn("Alex", "no", 5030.0, env=cam.env())
    t = turn("Alex", "actually, you can take a picture of me if you like", 5100.0, env=cam.env())
    assert t["fact"] and "brought up a picture themselves" in t["fact"]
    assert ledger("Alex", "brought_up")
    cam2 = Cam(ONE)
    turn("Alex", "just checking", 5101.0, env=cam2.env())
    assert not (folder("Alex") / "portrait.jpg").exists()        # bringing it up is not a yes; she asks, they answer


def test_not_now_is_a_soft_no_with_a_short_cooldown():
    asked("Sam", 2000.0)
    turn("Sam", "not right now", 2030.0, env=Cam(ONE).env())
    st = pc.status("Sam", now=2031.0)
    assert st["status"] == "declined_soft" and st["cooldown_until"] == 2030.0 + 24 * 3600
    assert turn("Sam", "hmm", 2040.0)["fact"] is None
    assert turn("Sam", "hmm again", 2030.0 + 25 * 3600)["fact"]


def test_unclear_never_assumes_and_the_question_stays_open_for_a_later_answer():
    asked("Sam", 2000.0)
    cam = Cam(ONE)
    t = turn("Sam", "what is it for?", 2030.0, env=cam.env())
    assert "not a clear yes or no" in t["fact"] and cam.calls == 0
    assert pc.status("Sam", now=2031.0)["status"] == "pending"
    t = turn("Sam", "hmm, I'm not sure", 2040.0, env=cam.env())
    assert cam.calls == 0 and pc.status("Sam", now=2041.0)["status"] == "pending"
    turn("Sam", "ok, go ahead then", 2050.0, env=cam.env())
    assert (folder("Sam") / "portrait.jpg").is_file()
    assert [r["answer"] for r in ledger("Sam", "answer")] == ["unclear", "unclear", "yes"]


def test_three_unclear_answers_close_it_and_she_can_ask_again_after_a_pause():
    asked("Sam", 2000.0)
    for k, text in enumerate(("why?", "hmm", "maybe")):
        turn("Sam", text, 2030.0 + k, env=Cam(ONE).env())
    st = pc.status("Sam", now=2040.0)
    assert st["status"] == "unclear" and st["cooldown_why"] == "unclear"
    assert turn("Sam", "so", 2050.0)["fact"] is None
    assert turn("Sam", "so", 2030.0 + 13 * 3600)["fact"]       # past both the 6 h pause and the 12 h offer gap
    assert ledger("Sam", "outcome")[-1]["outcome"] == "unclear_closed"


def test_an_unanswered_request_expires_and_a_late_yes_does_not_count():
    asked("Sam", 2000.0)
    cam = Cam(ONE)
    late = 2000.0 + pc.SCOPE.expire_s + 60
    turn("Sam", "yes go ahead", late, env=cam.env())
    assert cam.calls == 0 and not (folder("Sam") / "portrait.jpg").exists()
    assert [r["ev"] for r in ledger("Sam")][-2:] == ["expired", "outcome"]
    assert ledger("Sam", "outcome")[-1]["outcome"] == "expired"
    assert pc.status("Sam", now=late + 1)["status"] == "expired"


def test_one_open_question_at_a_time_and_nothing_to_ask_when_done():
    r1 = asked("Sam", 2000.0)
    t = turn("Sam", "um", 2031.0)
    assert pc.end_turn(t, "Would it be okay if I took your photo?", now=2032.0) is None       # already open
    cam = Cam(ONE)
    turn("Sam", "yes", 2040.0, env=cam.env())
    t = turn("Sam", "nice", 2050.0)
    assert pc.end_turn(t, "May I take another picture of you?", now=2051.0) is None            # already has one


def test_a_request_during_a_cooldown_is_recorded_as_such():
    asked("Sam", 2000.0)
    turn("Sam", "no", 2030.0)
    t = turn("Sam", "so", 2040.0)
    req = pc.end_turn(t, "Are you sure I can't take your picture?", now=2041.0)
    assert req and req["in_cooldown"] is True


# ------------------------------------------------------------------ withdrawal

def _with_portrait():
    asked("Sam", 2000.0)
    turn("Sam", "yes", 2030.0, env=Cam(ONE).env())
    assert (folder("Sam") / "portrait.jpg").is_file()


def test_withdrawal_deletes_the_file_and_records_it_and_cools_down_for_a_year():
    _with_portrait()
    (folder("Sam") / "notes.md").write_text("keep me")
    t = turn("Sam", "Please delete my picture.", 3000.0)
    assert not (folder("Sam") / "portrait.jpg").exists() and (folder("Sam") / "notes.md").read_text() == "keep me"
    assert "deleted" in t["fact"]
    w = ledger("Sam", "withdrawal")[-1]
    assert w["deleted"] == ["portrait.jpg"] and w["text"] == "Please delete my picture." and w["at"] == 3000.0
    st = pc.status("Sam", now=3001.0)
    assert st["status"] == "withdrawn" and st["cooldown_until"] == 3000.0 + 365 * 86400 and not st["has_portrait"]
    assert turn("Sam", "so", 4000.0)["fact"] is None


def test_a_negated_or_past_tense_mention_does_not_delete():
    _with_portrait()
    turn("Sam", "Please don't delete my picture.", 3000.0)
    turn("Sam", "Did you delete my photo?", 3010.0)
    assert (folder("Sam") / "portrait.jpg").is_file() and not ledger("Sam", "withdrawal")


def test_someone_else_cannot_withdraw_it():
    _with_portrait()
    turn("Alex", "delete Sam's picture please", 3000.0)
    turn("Alex", "Please delete my picture.", 3010.0)               # Alex has none: nothing happens, Sam's stays
    assert (folder("Sam") / "portrait.jpg").is_file() and not ledger("Sam", "withdrawal")


def test_a_withdrawal_from_an_unconfirmed_speaker_is_not_acted_on():
    _with_portrait()
    t = turn("Sam", "delete my picture", 3000.0, how="assumed, they introduced themselves earlier")
    assert (folder("Sam") / "portrait.jpg").is_file()
    assert ledger("Sam", "answer_unconfirmed")[-1]["kind"] == "withdrawal"
    assert "does not count" in t["fact"]


def test_the_operator_can_delete_it_from_the_people_page_and_it_is_recorded():
    _with_portrait()
    res = pc.operator_delete("Sam", now=3000.0)
    assert res["deleted"] == ["portrait.jpg"] and not (folder("Sam") / "portrait.jpg").exists()
    w = ledger("Sam", "withdrawal")[-1]
    assert w["tier"] == "operator" and w["channel"] == "people page"


def test_deleting_a_profile_removes_the_portrait_but_keeps_the_record(tmp_path):
    _with_portrait()
    import importlib
    import person_memory  # noqa: F401  (live copy)
    d = folder("Sam")
    entry = json.loads(Path(people.STATE_PATH).read_text())["Sam"]
    res = pc.on_profile_deleted("Sam", entry)
    assert res["deleted"] == ["portrait.jpg"] and not (d / "portrait.jpg").exists() and (d / "consent.jsonl").is_file()
    assert ledger("Sam", "withdrawal")[-1]["channel"] == "profile deleted"
    assert pc.on_profile_deleted("Nobody", {"person_id": "zzzz-9999"}) == {"deleted": []}      # no folder, nothing created
    assert not (Path(os.environ["ASTRA_PEOPLE_DIR"]) / "zzzz-9999").exists()


# ------------------------------------------------------------------ Discord, shadow, off

def test_discord_has_no_camera_so_a_yes_is_honest_about_it():
    asked("Mia", 2000.0, question="Mia, may I keep a photo of you? Only if you want.", channel="discord", how="on Discord, #general")
    cam = Cam(ONE)
    t = turn("Mia", "yes sure", 2030.0, env=cam.env(), channel="discord", how="on Discord, #general")
    assert cam.calls == 0 and not (folder("Mia") / "portrait.jpg").exists()
    assert ledger("Mia", "outcome")[-1]["outcome"] == "no_image_source" and "no camera" in t["fact"]
    assert ledger("Mia", "answer")[0]["channel"] == "discord" and ledger("Mia", "answer")[0]["tier"] == "strong"


def test_discord_offer_names_the_avatar_and_the_channel():
    turn("Mia", "hi", 1000.0, channel="discord", how="on Discord, DM")
    t = turn("Mia", "hello", 1010.0, channel="discord", how="on Discord, DM")
    assert "No camera on Discord" in t["fact"] and "avatar" in t["fact"]


def test_a_bridge_that_supplies_the_avatar_gets_a_portrait_with_source_avatar():
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (300, 200), (10, 20, 200)).save(buf, "PNG")
    asked("Mia", 2000.0, question="May I keep a photo of you?", channel="discord", how="on Discord, DM")
    turn("Mia", "yes", 2030.0, env={"avatar": lambda person: buf.getvalue()}, channel="discord", how="on Discord, DM")
    out = ledger("Mia", "outcome")[-1]
    assert out["outcome"] == "captured" and out["source"] == "avatar" and (folder("Mia") / "portrait.jpg").is_file()


def test_shadow_records_and_classifies_but_never_offers_or_captures(monkeypatch):
    monkeypatch.setenv(SW, "shadow")
    t = turn("Sam", "hello", 1000.0)
    t = turn("Sam", "how are you", 1010.0)
    assert t["fact"] is None and not ledger("Sam", "offer")
    req = pc.end_turn(t, "May I take your picture?", now=1011.0)
    assert req is not None
    cam = Cam(ONE)
    t = turn("Sam", "yes", 1020.0, env=cam.env())
    assert t["fact"] is None and cam.calls == 0 and not (folder("Sam") / "portrait.jpg").exists()
    assert ledger("Sam", "answer")[-1]["answer"] == "yes" and ledger("Sam", "outcome")[-1]["outcome"] == "shadow"
    with pc.turn_fact(t):
        assert pc.current_fact() is None


@pytest.mark.parametrize("val", ["", "0", "off", "no", "banana"])
def test_off_is_identical_nothing_written_no_fact(world, monkeypatch, val):
    monkeypatch.setenv(SW, val)
    before = _tree(world)
    assert pc.on() is False and pc.mode() == "off"
    assert pc.begin_turn("yes", speaker="Sam", how=STRONG, env=Cam(ONE).env(), now=1.0) is None
    for k in range(3):
        assert pc.begin_turn("hello", speaker="Sam", how=STRONG, now=1000.0 + k) is None
    assert pc.end_turn(None, "May I take your picture?") is None
    with pc.turn_fact(None):
        assert pc.current_fact() is None
    assert core.process_reply(pc.SCOPE, speaker="Sam", reply="May I take your picture?") is None
    assert _tree(world) == before                                # not one byte written anywhere


def _tree(root):
    out = {}
    for p in sorted(Path(root).rglob("*")):
        if p.is_file():
            out[str(p.relative_to(root))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def test_turning_it_on_does_not_touch_other_files_in_the_folder(world):
    f = folder("Sam")
    f.mkdir(parents=True)
    for n in ("profile.md", "notes.md", "facts.jsonl", "reactions.jsonl"):
        (f / n).write_text("x " + n)
    before = _tree(f)
    asked("Sam", 2000.0)
    turn("Sam", "yes", 2030.0, env=Cam(ONE).env())
    after = _tree(f)
    assert {k: v for k, v in after.items() if k in before} == before
    assert set(after) - set(before) == {"consent.jsonl", "portrait.jpg"}


def test_people_folders_regeneration_never_removes_the_ledger_or_portrait(world):
    import people_folders as pf
    asked("Sam", 2000.0)
    turn("Sam", "yes", 2030.0, env=Cam(ONE).env())
    book = json.loads(Path(people.STATE_PATH).read_text())
    pf.build_all(book)
    assert (folder("Sam") / "consent.jsonl").is_file() and (folder("Sam") / "portrait.jpg").is_file()


# ------------------------------------------------------------------ identity plumbing

def test_a_person_without_an_id_is_stamped_once_so_a_rename_cannot_strand_the_ledger():
    assert core.find_person("Nia")["person_id"] == ""
    asked("Nia", 2000.0, question="May I take your picture?")
    p = core.find_person("Nia")
    assert p["person_id"] and Path(p["dir"]).name == p["person_id"] and (Path(p["dir"]) / "consent.jsonl").is_file()


def test_the_ledger_survives_a_restart_state_is_folded_from_disk():
    asked("Sam", 2000.0)
    core._TURNS.clear()                                          # a new process
    st = core.fold(core.events(core.find_person("Sam"), "portrait"), pc.SCOPE, 2001.0)
    assert st["pending"] and st["pending"]["question"].startswith("May I take")
    turn("Sam", "yes", 2030.0, env=Cam(ONE).env())
    assert (folder("Sam") / "portrait.jpg").is_file()


def test_a_torn_ledger_line_never_hides_the_rest():
    asked("Sam", 2000.0)
    with open(folder("Sam") / "consent.jsonl", "a", encoding="utf-8") as fh:
        fh.write('{"ev": "answer", "scope": "port\n')
    assert pc.status("Sam", now=2001.0)["status"] == "pending"


# ------------------------------------------------------------------ memory_agent, the prompt fact

def test_the_prompt_fact_is_scoped_to_the_turn_and_capped():
    t = turn("Sam", "a", 1000.0)
    t = turn("Sam", "b", 1010.0)
    assert t["fact"]
    assert pc.current_fact() is None
    with pc.turn_fact(t):
        assert pc.current_fact() == t["fact"]
    assert pc.current_fact() is None
    for kind in ("captured", "face_not_found", "off_centre", "ambiguous_faces", "face_not_theirs", "camera_off", "camera_unavailable",
                 "face_backend_unavailable", "no_image_source", "declined", "declined_soft", "unclear", "withdrawn", "identity_unconfirmed"):
        assert len(pc.fact_outcome(kind, "A Rather Long Person Name Indeed", {"deleted": ["portrait.jpg"]})) <= pc.FACT_CHARS
        assert pc.fact_outcome(kind, "Sam").startswith("portrait:")


# ------------------------------------------------------------------ portrait_faces


def _attach_face_fit(fake):
    """Bind the real cam2 downscale helpers so the fake matches production."""
    import astra_faces as real_af
    fake.fit_for_faces = real_af.fit_for_faces
    fake.scale_boxes = real_af.scale_boxes


def test_portrait_faces_reads_astra_faces_without_changing_it(monkeypatch):
    import types
    fake = types.ModuleType("astra_faces")

    class FR:
        def face_locations(self, rgb): return [(10, 60, 60, 10), (20, 200, 90, 130)]
        def face_encodings(self, rgb, boxes): return [np.array([1.0]), np.array([2.0])]
        def compare_faces(self, known, enc, tolerance=0.55): return [bool(np.allclose(k, enc)) for k in known]
    fake._lib = lambda: FR()
    fake._load_known = lambda: None
    fake._to_rgb_uint8 = lambda a: np.ascontiguousarray(a)
    fake._known_encodings = [np.array([2.0])]
    fake._known_names = ["Sam"]
    fake._TOLERANCE = 0.55
    _attach_face_fit(fake)
    monkeypatch.setitem(sys.modules, "astra_faces", fake)
    import portrait_faces
    out = portrait_faces.detect(np.zeros((100, 300, 3), np.uint8))
    assert [(f["name"], f["box"]) for f in out] == [(None, (10, 60, 60, 10)), ("Sam", (20, 200, 90, 130))]
    big = np.zeros((800, 800, 3), np.uint8)
    fitted, scale = fake.fit_for_faces(big)
    assert fitted is not big and max(fitted.shape[0], fitted.shape[1]) <= 720 and scale > 1.0
    expect = fake.scale_boxes([(10, 60, 60, 10), (20, 200, 90, 130)], scale)
    out_big = portrait_faces.detect(big)
    assert [(f["name"], f["box"]) for f in out_big] == [(None, expect[0]), ("Sam", expect[1])]
    fake._lib = lambda: None
    assert portrait_faces.detect(np.zeros((10, 10, 3), np.uint8)) is None


def test_the_encodings_dropped_by_the_backend_means_no_names_at_all(monkeypatch):
    import types
    fake = types.ModuleType("astra_faces")

    class FR:
        def face_locations(self, rgb): return [(10, 60, 60, 10), (20, 200, 90, 130)]
        def face_encodings(self, rgb, boxes): return [np.array([2.0])]
        def compare_faces(self, *a, **k): return [True]
    fake._lib = lambda: FR(); fake._load_known = lambda: None; fake._to_rgb_uint8 = lambda a: a
    fake._known_encodings = [np.array([2.0])]; fake._known_names = ["Sam"]; fake._TOLERANCE = 0.55
    _attach_face_fit(fake)
    monkeypatch.setitem(sys.modules, "astra_faces", fake)
    import portrait_faces
    assert [f["name"] for f in portrait_faces.detect(np.zeros((100, 300, 3), np.uint8))] == [None, None]


# ------------------------------------------------------------------ the three hooks in app.py / memory_agent.py / person_memory.py

def _helper_block():
    src = (ROOT / "app.py").read_text(encoding="utf-8")
    a = src.index("_PORTRAIT_CONSENT = os.environ.get(")
    b = src.index("def _portrait_end(turn, reply):")
    b = src.index("\n\n", b)
    return src[a:b]


def _load_helpers(on):
    import types
    block = _helper_block().replace("if _PORTRAIT_CONSENT:\n    try:\n        import portrait_ui as _portrait_ui\n        _portrait_ui.install(app, log)",
                                    "if False:\n    try:\n        pass")
    ns = {"os": os, "_sys": sys, "__name__": "app", "log": types.SimpleNamespace(warn=lambda *a: None), "app": None}
    sys.modules.setdefault("app", types.ModuleType("app"))
    exec(compile(block, "app_helpers", "exec"), ns)
    ns["_PORTRAIT_CONSENT"] = on
    return ns


def test_app_helpers_are_inert_when_off():
    ns = _load_helpers(False)
    assert ns["_portrait_begin"]("yes", "Sam", STRONG, "web") is None
    with ns["_portrait_turn_fact"](None):
        assert pc.current_fact() is None
    assert ns["_portrait_end"](None, "May I take your picture?") is None


def test_app_helpers_drive_a_whole_turn_when_on():
    ns = _load_helpers(True)
    fake_app = sys.modules["app"]
    fake_app.brain = None
    t1 = ns["_portrait_begin"]("hi", "Sam", STRONG, "web")
    t2 = ns["_portrait_begin"]("how are you", "Sam", STRONG, "web")
    assert t2 and t2["fact"]
    with ns["_portrait_turn_fact"](t2):
        assert pc.current_fact() == t2["fact"]
    ns["_portrait_end"](t2, "Would you mind if I took a photo of you?")
    assert pc.status("Sam")["status"] == "pending"


def test_the_patched_files_differ_from_their_preimages_only_where_intended():
    import difflib
    for name, pre, adds in (("app.py", "app_base.py", 40), ("memory_agent.py", "memory_agent.py", 8), ("person_memory.py", "person_memory.py", 8), ("astra_faces.py", "astra_faces.py", 55)):
        a = (ROOT / "pre" / pre).read_text(encoding="utf-8").splitlines()
        b = (ROOT / name).read_text(encoding="utf-8").splitlines()
        d = [l for l in difflib.unified_diff(a, b, lineterm="", n=0) if l[:1] in "+-" and l[:3] not in ("+++", "---")]
        added = [l for l in d if l.startswith("+")]
        removed = [l for l in d if l.startswith("-")]
        later = 112 if name == "memory_agent.py" and "ASTRA_REPLY_READ_BUDGET" in "\n".join(b) else 0   # build 81 lands on the same file after build 80
        assert 0 < len(added) <= adds + 6 + later, (name, len(added))
        assert len(removed) <= 8, (name, removed)
        compile((ROOT / name).read_text(encoding="utf-8"), name, "exec")


def test_memory_agent_carries_the_fact_only_when_on():
    src = (ROOT / "memory_agent.py").read_text(encoding="utf-8")
    assert "context['portrait'] = _pc_fact" in src
    assert "ASTRA_PORTRAIT_CONSENT', '0').strip().lower() in ('1', 'on', 'yes', 'true')" in src


def test_person_memory_hook_calls_the_portrait_cleanup_before_the_profile_is_dropped():
    src = (ROOT / "person_memory.py").read_text(encoding="utf-8")
    assert src.index("on_profile_deleted") < src.index("data.pop(linked_name)")


# ------------------------------------------------------------------ the People page

def _client(tmp_path, monkeypatch):
    import flask
    import portrait_ui
    app = flask.Flask(__name__, static_folder=None)

    @app.get("/people")
    def people_page():
        return ('<!doctype html><html lang="en"><head><title>People</title></head><body><div id="list"></div>'
                '<section id="detail"></section></body></html>')
    portrait_ui.install(app)
    return app.test_client()


def test_people_page_gets_the_panel_only_when_on(world, monkeypatch):
    c = _client(world, monkeypatch)
    html = c.get("/people").get_data(as_text=True)
    assert "astra_portrait.js" in html and "astra_portrait.css" in html and html.count('data-astra-portrait="1"') == 2
    assert html.index("astra_portrait.css") < html.lower().index("</head>") and html.index("astra_portrait.js") < html.lower().index("</body>")
    monkeypatch.setenv(SW, "0")
    html = c.get("/people").get_data(as_text=True)
    assert "astra_portrait" not in html
    assert c.get("/api/people/portraits").status_code == 404


def test_portrait_routes_status_image_delete_and_local_only(world, monkeypatch):
    c = _client(world, monkeypatch)
    asked("Sam", 2000.0)
    turn("Sam", "yes", 2030.0, env=Cam(ONE).env())
    r = c.get("/api/people/portraits")
    d = r.get_json()
    assert d["mode"] == "on" and d["people"]["sam-0001"]["has_portrait"] is True and d["people"]["sam-0001"]["status"] == "granted_done"
    assert "claude-0001" not in d["people"] and "astra-0001" not in d["people"]            # agents and her own self are not people here
    assert d["people"]["alex-0001"]["status"] == "none"
    img = c.get("/api/people/sam-0001/portrait")
    assert img.status_code == 200 and img.mimetype == "image/jpeg" and img.headers["Cache-Control"] == "no-store"
    assert c.get("/api/people/alex-0001/portrait").status_code == 404
    s = c.get("/api/people/sam-0001/portrait/status").get_json()
    assert s["status"] == "granted_done" and s["history"][0]["ev"] == "request" and s["history"][1]["text"] == "yes"
    assert c.get("/api/people/nobody-0000/portrait/status").status_code == 404
    assert c.get("/api/people/sam-0001/portrait", environ_overrides={"REMOTE_ADDR": "10.0.0.5"}).status_code == 403
    assert c.post("/api/people/sam-0001/portrait/delete", headers={"Origin": "http://evil.example"}).status_code == 403
    r = c.post("/api/people/sam-0001/portrait/delete")
    assert r.status_code == 200 and r.get_json()["deleted"] == ["portrait.jpg"] and not (folder("Sam") / "portrait.jpg").exists()
    assert c.get("/api/people/sam-0001/portrait").status_code == 404
    assert c.get("/api/people/sam-0001/portrait/status").get_json()["status"] == "withdrawn"


def test_the_panel_script_sets_text_with_textcontent_never_innerhtml():
    js = (ROOT / "static" / "js" / "astra_portrait.js").read_text(encoding="utf-8")
    assert "innerHTML" not in js and "insertAdjacentHTML" not in js and "document.write" not in js and "eval(" not in js
    css = (ROOT / "static" / "css" / "astra_portrait.css").read_text(encoding="utf-8")
    assert "var(--a-" in css                                 # layered on build 78's tokens, with fallbacks


def test_a_file_that_cannot_be_removed_is_reported_not_hidden(world, monkeypatch):
    asked("Sam", 2000.0)
    turn("Sam", "yes", 2030.0, env=Cam(ONE).env())
    real_remove = os.remove
    def locked(path, *a, **k):
        if str(path).endswith("portrait.jpg"):
            raise PermissionError("in use")
        return real_remove(path, *a, **k)
    monkeypatch.setattr(os, "remove", locked)
    monkeypatch.setattr(time, "sleep", lambda s: None)
    t = turn("Sam", "please delete my picture", 2100.0)
    assert "could not be removed" in t["fact"] and "still on disk" in t["fact"]
    rows = [e for e in core.events(core.find_person("Sam"), "portrait") if e["ev"] == "withdrawal"]
    assert rows[-1]["deleted"] == [] and rows[-1]["failed"] == ["portrait.jpg"]


def test_the_portrait_route_leaves_no_handle_open_so_a_viewer_cannot_block_a_delete(world, monkeypatch):
    c = _client(world, monkeypatch)
    asked("Sam", 2000.0)
    turn("Sam", "yes", 2030.0, env=Cam(ONE).env())
    src = (ROOT / "portrait_ui.py").read_text(encoding="utf-8")
    assert "send_file(" not in src
    assert c.get("/api/people/sam-0001/portrait").status_code == 200



# ------------------------------------------------------------------ ASTRA_ENROLL_CONSENT_CHECK (enroll_b64)

import astra_faces as af  # noqa: E402
import person_memory as pm  # noqa: E402

ENROLL_SW = "ASTRA_ENROLL_CONSENT_CHECK"


def _grant_face(name, allowed=True):
    data = people._load()
    key, entry = pm._find(data, name)
    entry.setdefault("biometric_consent", {})["face"] = allowed
    people._save(data) if hasattr(people, "_save") else None
    # person_memory commits through people; write the store directly if needed
    Path(people.STATE_PATH).write_text(json.dumps(data), encoding="utf-8")
    return key


def _logs(monkeypatch):
    messages = []
    class Log:
        def info(self, msg, *a, **k):
            messages.append(str(msg) % a if a else str(msg))
        warning = debug = info
    monkeypatch.setattr(af, "log", Log())
    return messages


def _stub_enroll(monkeypatch, tmp_path, caplog=None):
    """A working enroll path: one face, write succeeds, no real recogniser and no live known_faces/."""
    known = tmp_path / "known_faces"
    known.mkdir(exist_ok=True)
    monkeypatch.setattr(af, "KNOWN_DIR", str(known))
    class Lib:
        def face_locations(self, rgb):
            return [(0, 8, 8, 0)]
        def face_encodings(self, rgb, boxes):
            return [object()]
    monkeypatch.setattr(af, "_lib", lambda: Lib())
    monkeypatch.setattr(af, "_decode_b64", lambda s: __import__("numpy").zeros((16, 16, 3), dtype="uint8"))
    monkeypatch.setattr(af, "_load_known", lambda: None)
    monkeypatch.setattr(af, "_to_rgb_uint8", lambda x: x)
    import cv2
    def imwrite(path, frame):
        Path(path).write_bytes(b"\xff\xd8\xff" + b"0" * 20)  # not a real jpeg; just a file
        return True
    monkeypatch.setattr(cv2, "imwrite", imwrite)
    calls = {"lib": 0}
    real_lib = af._lib
    def counted():
        calls["lib"] += 1
        return real_lib() if not isinstance(real_lib, type(lambda: None)) else Lib()
    # recount through a wrapper already replacing _lib; just track via Lib use
    return known, calls


def test_enroll_b64_has_no_in_tree_callers():
    """The live tree (and every staged py besides astra_faces itself) must not call enroll_b64.
    The /people upload path is person_memory.enroll_face, which already checks consent."""
    hits = []
    for folder in (TREE, ROOT):
        for path in folder.glob("*.py"):
            if path.name == "astra_faces.py":
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            if "enroll_b64" in text:
                hits.append(str(path.relative_to(folder.parent)))
    for path in (TREE / "people_api.py", ROOT / "person_memory.py", TREE / "person_memory.py"):
        if path.exists():
            src = path.read_text(encoding="utf-8")
            assert "enroll_b64" not in src
            if path.name == "people_api.py":
                assert "memory.enroll_face(" in src
    assert hits == []


def test_enroll_b64_off_is_today_and_writes_without_consent(world, tmp_path, monkeypatch):
    monkeypatch.delenv(ENROLL_SW, raising=False)
    known, _ = _stub_enroll(monkeypatch, tmp_path)
    messages = _logs(monkeypatch)
    assert af.enroll_b64("Sam", "ZmFrZQ==") is True
    assert (known / "Sam.jpg").is_file()
    assert not any("have not given permission" in m for m in messages)


def test_enroll_b64_refuses_without_face_consent_and_logs_honestly(world, tmp_path, monkeypatch):
    monkeypatch.setenv(ENROLL_SW, "1")
    known, _ = _stub_enroll(monkeypatch, tmp_path)
    messages = _logs(monkeypatch)
    assert af.enroll_b64("Sam", "ZmFrZQ==") is False
    assert not (known / "Sam.jpg").exists()
    assert any("I did not learn Sam: they have not given permission to keep a face reference." in m for m in messages)
    lib_called = {"n": 0}
    real = af._lib
    def wrap():
        lib_called["n"] += 1
        return real()
    monkeypatch.setattr(af, "_lib", wrap)
    af.enroll_b64("Sam", "ZmFrZQ==")
    assert lib_called["n"] == 0          # refused before any face work


def test_enroll_b64_with_consent_writes_the_reference(world, tmp_path, monkeypatch):
    monkeypatch.setenv(ENROLL_SW, "1")
    _grant_face("Sam", True)
    known, _ = _stub_enroll(monkeypatch, tmp_path)
    assert af.enroll_b64("Sam", "ZmFrZQ==") is True
    assert (known / "Sam.jpg").is_file()


def test_enroll_b64_consent_is_alias_safe_and_refuses_agents_unknown_and_discord(world, tmp_path, monkeypatch):
    monkeypatch.setenv(ENROLL_SW, "1")
    _grant_face("Sam", True)
    known, _ = _stub_enroll(monkeypatch, tmp_path)
    messages = _logs(monkeypatch)
    assert af.enroll_b64("Samuel", "ZmFrZQ==") is True          # alias of Sam, who consented
    assert (known / "Samuel.jpg").is_file()
    messages.clear()
    assert af.enroll_b64("Claude", "ZmFrZQ==") is False         # agent
    assert any("biometric enrollment is for person profiles" in m for m in messages)
    assert not (known / "Claude.jpg").exists()
    messages.clear()
    assert af.enroll_b64("Mia", "ZmFrZQ==") is False            # discord kind
    assert any("person profiles" in m for m in messages)
    messages.clear()
    assert af.enroll_b64("Nobody", "ZmFrZQ==") is False
    assert any("I do not have a person by that name, so I cannot have their permission" in m for m in messages)
    messages.clear()
    assert af.enroll_b64("Alex", "ZmFrZQ==") is False           # person, no consent
    assert any("have not given permission" in m for m in messages)


def test_enroll_b64_explicit_zero_is_today(world, tmp_path, monkeypatch):
    monkeypatch.setenv(ENROLL_SW, "0")
    known, _ = _stub_enroll(monkeypatch, tmp_path)
    assert af.enroll_b64("Claude", "ZmFrZQ==") is True         # today: no check, even an agent name writes
    assert (known / "Claude.jpg").is_file()


def test_enroll_face_still_refuses_without_consent_on_its_own(world):
    """The /people path is unchanged: enroll_face, not enroll_b64, and it still checks."""
    import inspect
    src = inspect.getsource(pm.enroll_face)
    assert "enroll_b64" not in src
    assert "biometric_consent" in src
    with pytest.raises(ValueError, match="Ask permission to retain a face reference first"):
        pm.enroll_face("Sam", b"not-a-photo")
