import subprocess
import os
import re
import time


class AstraMouth:
    _MISSING_WARNED = False

    def __init__(self, piper_path="./piper.exe"):
        self.base_path = os.path.dirname(os.path.abspath(__file__))
        virgin = r"C:\Astra\ASTRA_virgin_start_FINAL\astra_virgin"
        possible_paths = [
            os.path.abspath(piper_path),
            os.path.join(self.base_path, "piper", "piper.exe"),
            os.path.join(self.base_path, "piper.exe"),
            os.path.join(virgin, "piper", "piper.exe"),
            os.path.join(virgin, "piper.exe"),
        ]
        self.piper_bin = None
        for path in possible_paths:
            if os.path.exists(path):
                self.piper_bin = path
                break
        if not self.piper_bin:
            self.piper_bin = os.path.abspath(piper_path)

        model_candidates = [
            os.path.join(self.base_path, "en_GB-alba-medium.onnx"),
            os.path.join(virgin, "en_GB-alba-medium.onnx"),
        ]
        self.model = next(
            (m for m in model_candidates if os.path.exists(m)),
            model_candidates[0],
        )
        self.config = self.model + ".json"
        self.output_file = os.path.join(self.base_path, "astra_voice.wav")
        self._check_assets()

    def _check_assets(self):
        missing = []
        if not os.path.exists(self.model):
            missing.append("model")
        if not self.piper_bin or not os.path.exists(self.piper_bin):
            missing.append("piper")
        if missing and not AstraMouth._MISSING_WARNED:
            print(f"[MOUTH] Voice offline (missing: {', '.join(missing)}).")
            AstraMouth._MISSING_WARNED = True

    def _clean_text(self, text):
        text = re.sub(r"\[\[.*?\]\]", "", text)
        text = re.sub(r"\*.*?\*", "", text)
        return text.strip()

    def speak(self, text):
        clean_text = self._clean_text(text)
        if not clean_text:
            return
        if not self.piper_bin or not os.path.exists(self.piper_bin):
            return
        if not os.path.exists(self.model):
            return
        try:
            cmd = [
                self.piper_bin,
                "--model", self.model,
                "--output_file", self.output_file,
            ]
            # She sounds like her body is doing.
            #
            # efferent() has been computing voiceRate every frame -- 0.88 in
            # shutdown, 1.1 mobilised, slower still as she wears down over a
            # long day -- and it reached neither the lipsync tempo nor the TTS.
            # She sounded identical exhausted and bright.
            #
            # piper's length_scale is duration, so it is the inverse of rate.
            # Clamped: this should colour her voice, never make her
            # unintelligible. Best-effort -- if her body is not reporting, she
            # speaks at her ordinary tempo.
            try:
                import interoception as _io  # noqa: PLC0415
                _b = _io.read()
                _rate = (_b.get("voiceRate")
                         if isinstance(_b.get("voiceRate"), (int, float)) else None)
                if _rate is None:
                    _worn = _b.get("worn")
                    if isinstance(_worn, (int, float)) and _worn > 0.35:
                        _rate = 1.0 - 0.10 * ((_worn - 0.35) / 0.65)
                if _rate:
                    _ls = max(0.85, min(1.25, 1.0 / max(0.5, float(_rate))))
                    if abs(_ls - 1.0) > 0.01:
                        cmd.extend(["--length_scale", f"{_ls:.3f}"])
            except Exception:  # noqa: BLE001
                pass
            if os.path.exists(self.config):
                cmd.extend(["--config", self.config])
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            proc.communicate(input=clean_text.encode("utf-8"), timeout=60)
        except Exception:
            pass
