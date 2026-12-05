"""body_parts.py -- one list of her body parts, and every name her code already uses for them (selfmap_r26, Wren, 3 Nov 2026).

Read-only data. Nothing here moves her or changes a choice. astra_body_parts.mjs holds the same table for the page;
the r26 tests check that the two are identical.

PARTS: the canonical names. PARENT: which larger part a part belongs to (palm_left -> hand_left -> arm_left).
ALIASES: every other name for the same part, grouped by the code that uses it:
  zones   the 7 interact zones (astra_interact_zones.mjs ZONE_BONES / ZONE_REACTIONS: head, handL, handR, chest, hips, leg, body)
  felt    the 12 soft-tissue FELT_ZONE names (astra_soft_tissue.mjs) and their region keys (bust-L ...)
  self    the 21 SELF_PARTS keys and their zone words (astra_self_touch.mjs), and the hand-side zones (left-palm, left-fingertips)
  bones   the 22 rig bones proprioception measures (astra_proprioception.mjs NEEDED) and the VRM bone names self-touch uses
  eff     the efference channels (astra_efference.mjs OBSERVED)
  reach   the reach map sides (astra_body_schema.mjs reach.left / reach.right)
STREAMS: where a reading came from. "camera" is the real world through her camera; "own_eyes" and "mirror" are her own
simulated space. They are separate streams and are never merged.
"""
from __future__ import annotations

PARTS = (
    "body", "head", "forehead", "cheek_left", "cheek_right", "chin", "mouth", "brow", "neck",
    "trunk", "spine", "chest", "chest_left", "chest_right", "belly", "hips", "hip_left", "hip_right",
    "seat_left", "seat_right",
    "arm_left", "arm_right", "shoulder_left", "shoulder_right", "upper_arm_left", "upper_arm_right",
    "elbow_left", "elbow_right", "forearm_left", "forearm_right", "hand_left", "hand_right",
    "palm_left", "palm_right", "fingers_left", "fingers_right",
    "legs", "thigh_left", "thigh_right", "knee_left", "knee_right", "calf_left", "calf_right",
    "foot_left", "foot_right", "toe_left", "toe_right",
    "centre_of_mass", "heading", "voice",
)

PARENT = {
    "forehead": "head", "cheek_left": "head", "cheek_right": "head", "chin": "head", "mouth": "head", "brow": "head",
    "neck": "trunk", "spine": "trunk", "chest": "trunk", "chest_left": "chest", "chest_right": "chest", "belly": "trunk",
    "hips": "trunk", "hip_left": "hips", "hip_right": "hips", "seat_left": "hips", "seat_right": "hips",
    "shoulder_left": "arm_left", "upper_arm_left": "arm_left", "elbow_left": "arm_left", "forearm_left": "arm_left",
    "hand_left": "arm_left", "palm_left": "hand_left", "fingers_left": "hand_left",
    "shoulder_right": "arm_right", "upper_arm_right": "arm_right", "elbow_right": "arm_right", "forearm_right": "arm_right",
    "hand_right": "arm_right", "palm_right": "hand_right", "fingers_right": "hand_right",
    "thigh_left": "legs", "knee_left": "legs", "calf_left": "legs", "foot_left": "legs", "toe_left": "foot_left",
    "thigh_right": "legs", "knee_right": "legs", "calf_right": "legs", "foot_right": "legs", "toe_right": "foot_right",
    "head": "body", "trunk": "body", "arm_left": "body", "arm_right": "body", "legs": "body",
    "centre_of_mass": "body", "heading": "body", "voice": "body",
}

ALIASES = {
    "zones": {"head": "head", "handL": "hand_left", "handR": "hand_right", "chest": "chest", "hips": "hips",
              "leg": "legs", "body": "body"},
    "felt": {"chest-left": "chest_left", "chest-right": "chest_right", "seat-left": "seat_left", "seat-right": "seat_right",
             "left-upper-arm": "upper_arm_left", "right-upper-arm": "upper_arm_right",
             "left-forearm": "forearm_left", "right-forearm": "forearm_right",
             "left-thigh": "thigh_left", "right-thigh": "thigh_right", "left-calf": "calf_left", "right-calf": "calf_right",
             "bust-L": "chest_left", "bust-R": "chest_right", "glute-L": "seat_left", "glute-R": "seat_right",
             "uparm-L": "upper_arm_left", "uparm-R": "upper_arm_right", "loarm-L": "forearm_left", "loarm-R": "forearm_right",
             "upleg-L": "thigh_left", "upleg-R": "thigh_right", "loleg-L": "calf_left", "loleg-R": "calf_right"},
    "self": {"forehead": "forehead", "cheek_left": "cheek_left", "cheek_right": "cheek_right", "chin": "chin",
             "neck": "neck", "chest": "chest", "belly": "belly", "hip_left": "hip_left", "hip_right": "hip_right",
             "thigh_left": "thigh_left", "thigh_right": "thigh_right", "knee_left": "knee_left", "knee_right": "knee_right",
             "upper_arm_left": "upper_arm_left", "upper_arm_right": "upper_arm_right",
             "forearm_left": "forearm_left", "forearm_right": "forearm_right",
             "hand_left": "hand_left", "hand_right": "hand_right", "palm_left": "palm_left", "palm_right": "palm_right",
             "left-cheek": "cheek_left", "right-cheek": "cheek_right", "chest-centre": "chest",
             "left-hip": "hip_left", "right-hip": "hip_right", "left-knee": "knee_left", "right-knee": "knee_right",
             "back of the left hand": "hand_left", "back of the right hand": "hand_right",
             "left-palm": "palm_left", "right-palm": "palm_right",
             "left-fingertips": "fingers_left", "right-fingertips": "fingers_right"},
    "bones": {"hips": "hips", "spine": "spine", "chest": "chest", "chestUpper": "chest", "upperChest": "chest",
              "neck": "neck", "head": "head",
              "leftShoulder": "shoulder_left", "leftArm": "upper_arm_left", "leftForeArm": "forearm_left", "leftHand": "hand_left",
              "rightShoulder": "shoulder_right", "rightArm": "upper_arm_right", "rightForeArm": "forearm_right", "rightHand": "hand_right",
              "leftUpLeg": "thigh_left", "leftLeg": "calf_left", "leftFoot": "foot_left", "leftToe": "toe_left",
              "rightUpLeg": "thigh_right", "rightLeg": "calf_right", "rightFoot": "foot_right", "rightToe": "toe_right",
              "leftUpperArm": "upper_arm_left", "leftLowerArm": "forearm_left", "leftUpperLeg": "thigh_left", "leftLowerLeg": "calf_left",
              "rightUpperArm": "upper_arm_right", "rightLowerArm": "forearm_right", "rightUpperLeg": "thigh_right", "rightLowerLeg": "calf_right",
              "leftMiddleProximal": "fingers_left", "rightMiddleProximal": "fingers_right"},
    "eff": {"leftArmElev": "shoulder_left", "rightArmElev": "shoulder_right", "leftElbow": "elbow_left", "rightElbow": "elbow_right",
            "leftHipFlex": "hip_left", "rightHipFlex": "hip_right", "leftKnee": "knee_left", "rightKnee": "knee_right",
            "trunkFlex": "trunk", "trunkTwist": "trunk", "neckPitch": "neck", "neckTwist": "neck",
            "comFwd": "centre_of_mass", "comLat": "centre_of_mass", "comUp": "centre_of_mass", "yaw": "heading",
            "faceMouth": "mouth", "faceBrow": "brow", "faceBrowIn": "brow"},
    "reach": {"left": "arm_left", "right": "arm_right"},
}

STREAMS = ("proprio", "vestibular", "touch_skin", "touch_self", "reach", "own_eyes", "mirror", "camera", "sound", "action")
SOURCES = ("self", "other", "unknown")
SIMULATED_STREAMS = ("own_eyes", "mirror")      # her own simulated space
REAL_STREAMS = ("camera",)                       # the real world, through her camera


def canonical(name, family=None):
    """The canonical part for any name her code uses; None when unknown. `family` limits the lookup to one alias group."""
    if name is None:
        return None
    s = str(name).strip()
    if s in PARTS:
        return s
    groups = [ALIASES[family]] if family in ALIASES else list(ALIASES.values())
    for g in groups:
        if s in g:
            return g[s]
    return None


def ancestors(part):
    """The part, then each larger part it belongs to, up to body."""
    out, p, n = [], canonical(part), 0
    while p and n < 8:
        out.append(p)
        p = PARENT.get(p)
        n += 1
    return out


def table():
    """The whole table as plain data (the tests compare this with the page copy)."""
    return {"parts": list(PARTS), "parent": dict(PARENT), "aliases": {k: dict(v) for k, v in ALIASES.items()},
            "streams": list(STREAMS), "sources": list(SOURCES)}
