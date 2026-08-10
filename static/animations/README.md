# Mixamo animation FBX

Place **Mixamo** FBX files here (Without Skin preferred, or With Skin).

## Required for gesture retarget

| file (suggested) | Mixamo search name | clip id |
|------------------|--------------------|---------|
| `SambaDancing.fbx` | Samba Dancing | `samba` |
| `Waving.fbx` | Waving | `wave` |
| `Pointing.fbx` | Pointing | `point` |
| `StandingGreeting.fbx` | Standing Greeting | `highFive` |
| `Punching.fbx` | Punching (fist-bump proxy) | `fistBump` |
| `Walking.fbx` | Walking | `walk` |
| `FemaleStartWalking.fbx` | Female Start Walking | `walkStart` |
| `FemaleStopWalking.fbx` | Female Stop Walking | `walkStop` |
| `FemaleStopAndStartWalking.fbx` | Female Stop And Start Walking | `walkStopStart` |
| `Turning.fbx` | Right Turn / Turning | `turn` |
| `Idle.fbx` | Idle | `idle` *(optional)* |

## How to download (Adobe Mixamo)

1. Open https://www.mixamo.com/ (free Adobe account)
2. Pick **Y Bot** or **X Bot** (standard Mixamo skeleton)
3. Search the animation name above
4. Download settings:
   - **Format:** FBX
   - **Skin:** Without Skin (smaller) *or* With Skin
   - **FPS:** 30
   - **Keyframe Reduction:** none
5. Save as the **suggested filename** into this folder
6. Run:

```bash
python runs/mixamo_retarget_run.py --port 8099 --all
# or one clip:
python runs/mixamo_retarget_run.py --port 8099 --clip wave
```

`mixamo_fetch_clips.py` will list missing files and re-scan the folder.

## Public samples already vendored

| file | source |
|------|--------|
| `SambaDancing.fbx` | three.js examples / Mixamo |
| `mixamo_character.fbx` | three.js examples (`mixamo.fbx`) |
