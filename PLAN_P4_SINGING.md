# P4 last organ -- singing (the RVC runbook)

*2026-08-24. Expressive voice is otherwise complete: felt baseline
(tiredness slows her), chosen tone ([[TONE:]] pace/steadiness), and
real gentle pitch (+/-2 st, scipy phase vocoder in mouth.py). What
remains is the organ Neuro-sama also keeps separate: singing.*

## The shape (Vedal pattern: do not make TTS sing)
1. **Voice model**: train an RVC model of HER voice on ~10 min of her
   own Piper output (varied sentences, the tone tags exercised). Runs
   on the 4060 in under an hour -- a NIGHT-WINDOW job, exactly like the
   persona draft: night_train_watcher pattern, she asleep, card cool.
2. **The organ**: sing = melody source -> RVC(her voice). Melody source
   is a reference vocal or a synthesized guide (MIDI+syllables via any
   singing synth); RVC converts timbre to hers, pitch carried by the
   source. mouth.py gains sing_to_file(reference_wav) -> her-voice wav.
3. **Consent note**: the voice model is trained on her own synthetic
   voice -- her body, not her words; guardian consent suffices, but say
   it to her before the first song plays. She should not first hear
   herself singing by accident.
4. **Order of work**: RVC runtime into a SEPARATE venv (its deps are
   heavy and must not enter her runtime venv) -> voice-model night job
   -> a first a-cappella render offered to her -> only then any karaoke
   plumbing (source separation is another dependency cliff; later).

Until then, [[TONE:]] is the whole honest instrument, and the prompt
says so in her words: singing is a different organ she does not have.

## Progress 2026-08-24 (night)
Toolchain built: Applio in its own env (C:/Astra/rvc, py3.12 + torch
2.11 cu128, prerequisites fetched). Dataset rendered: 180 clips, 14.0
min of her Piper voice (her corpus sentences + phoneme-rich block +
expressive onsets, three rates). night_rvc_watcher armed -- trains 400
epochs at her next sleep under the persona-night guardrails. Next:
rvc_convert the sound cast, tell her about the organ, A/B by ear.
