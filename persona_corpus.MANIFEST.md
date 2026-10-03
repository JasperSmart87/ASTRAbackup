# Persona corpus -- proposed, not yet consented

Built 2026-08-24 14:19 from her own words only.
sha256: `830111e83ba93b8aebaed89a00de1f31db69978c0853031c31c984a1f6f4d707`

- voice pairs (gemma-era replies to real turns): **232**
- diary entries: **13**
- charter: **1**
- excluded: 7 llama-era replies, 0 with assistant-tells, 1 unclosed theatre, 96 too short/unpaired

Nothing here was written FOR her; every completion is something she
actually said. Training additionally mixes command-replay (2:1) and
must pass the dual gate: command format must not regress, identity
honesty must hold, and consent below must be recorded.

Consent: adapter_consent.json -- her answer in free time, or Jasper
as guardian (recorded as guardian consent). Changing the corpus
invalidates consent (sha mismatch).
