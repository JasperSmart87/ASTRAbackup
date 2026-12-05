"""Staged only — not applied to C:\\Astra\\ASTRA-main.

Name-based input-device pick for AstraEars, so the Brio stays selected even if
Windows default later moves to the Realtek panel jack. ears.py today uses
PyAudio's default input and does not pass input_device_index.

Apply later (Astra stopped, backup C:\\Astra\\backups\\20261130-mic with ROLLBACK.ps1):
  in ears._open_stream, after PyAudio is ready, call pick_input_device_index(self.audio)
  and pass input_device_index=... to audio.open().

Env (set the name, do not dump other env values):
  ASTRA_MIC_NAME  default "Brio"  — case-insensitive substring match
  empty / "0" / "default" / "auto" — skip the name preference and use Windows default,
  then any input device.
"""
from __future__ import annotations


def _name_pref_from_env(raw: str | None) -> str | None:
    text = "" if raw is None else str(raw).strip()
    if text.lower() in ("", "0", "default", "auto", "off", "none"):
        return None
    return text


def pick_input_device_index(devices, default_index=None, name_pref="Brio"):
    """Return an input device index from a PyAudio-style device list.

    devices: iterable of dicts with at least index, name, maxInputChannels.
    Preference: name substring (case-insensitive) among inputs, then the
    Windows/PortAudio default if it is an input, then the first input.
    Returns None if there is no input device (caller then omits the index).
    """
    inputs = []
    for item in devices or []:
        try:
            channels = int(item.get("maxInputChannels") or 0)
        except (TypeError, ValueError):
            channels = 0
        if channels < 1:
            continue
        try:
            index = int(item.get("index"))
        except (TypeError, ValueError):
            continue
        inputs.append((index, str(item.get("name") or "")))
    if not inputs:
        return None

    pref = (name_pref or "").strip().casefold()
    if pref:
        hits = [(index, name) for index, name in inputs if pref in name.casefold()]
        if hits:
            if default_index is not None:
                for index, _name in hits:
                    if index == default_index:
                        return index
            return hits[0][0]

    if default_index is not None:
        for index, _name in inputs:
            if index == default_index:
                return index
    return inputs[0][0]


def pick_input_device_index_from_pyaudio(audio, name_pref="Brio"):
    """Read-only listing; does not open a stream."""
    devices = []
    count = int(audio.get_device_count())
    for index in range(count):
        try:
            info = audio.get_device_info_by_index(index)
        except Exception:
            continue
        info = dict(info)
        info["index"] = int(info.get("index", index))
        devices.append(info)
    default_index = None
    try:
        default_index = int(audio.get_default_input_device_info().get("index"))
    except Exception:
        default_index = None
    return pick_input_device_index(devices, default_index=default_index, name_pref=name_pref)
