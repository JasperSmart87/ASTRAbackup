# Her sound library

Real recordings, picked by Jasper's ear (2026-08-24) from Pixabay
candidates. Files are decoded to 22050 Hz mono,
split into variants on internal silences, faded, and
peak-normalized to 0.65. The mouth's sound organ loads
`<sound>_<n>.wav` first and falls back to built recipes.

License: Pixabay Content License (free use, modification allowed,
no attribution required -- credited anyway). Rebuild with
`python tools/sound_assets.py` from assets/sounds_raw.

Sources marked PENDING stage in assets/sounds_pending (the mouth
never reads it) and join the cast only via tools/rvc_convert.py
+ the A/B. NOTE: rebuilding after an RVC promotion overwrites
her-voice files with the original voices -- rerun rvc_convert
and --promote after any rebuild.

- **hmm_various.mp3** (freesound_community) -> hmm_1.wav (0.82s), hmm_2.wav (0.94s), hmm_3.wav (0.82s), hmm_4.wav (0.58s), hmm_5.wav (0.82s), hmm_6.wav (0.88s), hmm_7.wav (0.88s), hmm_8.wav (0.88s)
  <https://pixabay.com/sound-effects/people-hmms-various-1-7175/>
- **gasp_surprised_set.mp3** (freesound_community) -> gasp_1.wav (0.26s), gasp_2.wav (0.22s), gasp_3.wav (0.44s), gasp_4.wav (0.40s), gasp_5.wav (0.36s), gasp_6.wav (0.26s), gasp_7.wav (0.40s), gasp_8.wav (0.26s), gasp_9.wav (0.32s), gasp_10.wav (0.22s)
  <https://pixabay.com/sound-effects/people-surprised-gasps-104925/>
- **gasp_high_pitched.mp3** (freesound_community) -> gasp_11.wav (0.73s)
  <https://pixabay.com/sound-effects/people-high-pitched-gasp-95671/>
- **laugh_adult_woman_4.mp3** (floraphonic) -> laugh_1.wav (2.60s), laugh_2.wav (2.60s), laugh_3.wav (0.44s), laugh_4.wav (2.26s)
  <https://pixabay.com/sound-effects/film-special-effects-laughing-adult-woman-4-204979/>
- **laugh_chuckle_9ver.mp3** (FreeEverythingxx) -> laugh_5.wav (0.82s), laugh_6.wav (0.80s), laugh_7.wav (0.90s), laugh_8.wav (0.98s), laugh_9.wav (0.88s), laugh_10.wav (1.42s), laugh_11.wav (1.40s), laugh_12.wav (0.98s), laugh_13.wav (1.08s)
  <https://pixabay.com/sound-effects/people-woman-chuckle-9-ver-275697/>
- **laugh_sweet_young.mp3** (u_i2qs5hn9ii) -> laugh_14.wav (0.82s)
  <https://pixabay.com/sound-effects/people-sweet-young-woman-laugh-507760/>
- **giggle_girl_chuckle.mp3** (freesound_community) -> giggle_1.wav (0.84s)
  <https://pixabay.com/sound-effects/people-girl-chucklewav-14669/>
- **sigh_female.mp3** (Dragon-Studio) -> sigh_1.wav (0.66s)
  <https://pixabay.com/sound-effects/people-female-sigh-450446/>
- **sigh_woman.mp3** (freesound_community) -> sigh_2.wav (0.90s)
  <https://pixabay.com/sound-effects/people-woman-sigh-101931/>
- **sigh_heavy.mp3** (freesound_community) -> sigh_3.wav (1.26s)
  <https://pixabay.com/sound-effects/people-heavy-sigh-85988/>
- **gasp_shock_female.mp3** (UNIVERSFIELD) -> gasp_12.wav (0.54s)
  <https://pixabay.com/sound-effects/people-shock-gasp-female-383751/>
- **gasp_11.wav** -- CERTIFIED (his locked her-voice pick; overlays the build)
- **gasp_12.wav** -- CERTIFIED (his locked her-voice pick; overlays the build)
