import os

try:
    import pyaudio
    HAS_PYAUDIO = True
except ImportError:
    HAS_PYAUDIO = False

import wave
import struct

try:
    from faster_whisper import WhisperModel
    HAS_WHISPER = True
except ImportError:
    HAS_WHISPER = False
    WhisperModel = None



# Idle-listening chatter ([LISTENING], the live [QUIET] meter, and per-cycle
# "No speech detected" timeouts) fires every ~10s on an unattended mic and
# buries real cognition in the console. Gated behind ASTRA_EARS_VERBOSE=1.
# Real events (detected speech, cutoff, errors) always print.
_EARS_VERBOSE = __import__("os").environ.get("ASTRA_EARS_VERBOSE", "") not in ("", "0", "false", "False")


class AstraEars:
    # Add 'device' to the arguments here
    def __init__(self, model_size="base", device="cpu", compute_type="int8"):
        if not HAS_WHISPER:
            print("[EARS]: ⚠️  faster_whisper not installed. Audio input disabled.")
            self.model = None
            return

        if not HAS_PYAUDIO:
            print("[EARS]: ⚠️  pyaudio not installed. Audio input disabled.")
            self.model = None
            return

        print(f"[EARS]: Initializing Whisper ({model_size}) on {device}...")

        # Use the device passed in the arguments
        self.model = WhisperModel(model_size, device=device, compute_type=compute_type)
        self.format = pyaudio.paInt16
        self.channels = 1
        self.rate = 16000
        self.chunk = 1024
        self.audio = pyaudio.PyAudio()

       

        # --- ADJUST THESE BASED ON DEBUG OUTPUT ---

        self.silence_threshold = 200  # Lowered default

        self.silence_duration = 1.5    # Seconds of silence before cutoff

        self.max_listen_time = 10      # Max seconds to wait for speech start

       

    def listen(self):
        if getattr(self, "model", None) is None:
            return None
        if self.model is None:
            return None
        if _EARS_VERBOSE:
            print("\n[LISTENING - speak now]...")

        stream = self.audio.open(format=self.format, channels=self.channels,

                                 rate=self.rate, input=True,

                                 frames_per_buffer=self.chunk)

       

        frames = []

        silent_chunks = 0

        max_silent_chunks = int(self.rate / self.chunk * self.silence_duration)

        idle_chunks = 0

        max_idle_chunks = int(self.rate / self.chunk * self.max_listen_time)

        active_speech = False



        try:

            while True:

                data = stream.read(self.chunk, exception_on_overflow=False)

                frames.append(data)

               

                rms = self._get_rms(data)

                meter = "-" * int(rms / 100)

               

                if rms > self.silence_threshold:

                    print(f"|{meter.ljust(50)}| {int(rms)} [SPEECH]", end="\r")

                    active_speech = True

                    silent_chunks = 0

                else:

                    if _EARS_VERBOSE:
                        print(f"|{meter.ljust(50)}| {int(rms)} [QUIET] ", end="\r")

                    if active_speech:

                        silent_chunks += 1

                    else:

                        idle_chunks += 1



                if active_speech and silent_chunks > max_silent_chunks:

                    print("\n[EARS]: Cutoff reached. Processing...")

                    break

               

                if not active_speech and idle_chunks > max_idle_chunks:

                    if _EARS_VERBOSE:
                        print("\n[EARS]: No speech detected (Timeout).")

                    break

                   

        except Exception as e:

            print(f"\n[EARS ERROR]: {e}")

           

        finally:

            # Guarantees the microphone is released even if it crashes

            stream.stop_stream()

            stream.close()

       

        if active_speech:

            return self._transcribe(frames)

        return None

   

    def _get_rms(self, data):

        count = len(data) / 2

        format = "%dh" % count

        shorts = struct.unpack(format, data)

        sum_squares = sum(s**2 for s in shorts)

        return (sum_squares / count)**0.5



    def _transcribe(self, frames):

        temp_file = "temp_ears.wav"

        wf = wave.open(temp_file, 'wb')

        wf.setnchannels(self.channels)

        wf.setsampwidth(self.audio.get_sample_size(self.format))

        wf.setframerate(self.rate)

        wf.writeframes(b''.join(frames))

        wf.close()



        # Transcribe

        segments, info = self.model.transcribe(temp_file, beam_size=5)

        # Threshold tuned down from 0.85 → 0.6. The original cutoff was so
        # strict that even clearly-spoken short utterances ("Astra") routinely
        # came back at 0.60-0.80 language-confidence and got dropped before
        # the wake-word check ran. 0.6 keeps obvious background hum out (it
        # scores 0.3-0.5) while letting real speech through. If the
        # transcribed text is empty after this, the next block handles it.
        if info.language != "en" or info.language_probability < 0.6:
            print(f"[EARS]: Junk noise filtered (Prob: {info.language_probability})")
            return None

        text = " ".join([segment.text for segment in segments]).strip()

        # Clean up the temp file so successive listens don't accrete junk.
        try:
            if os.path.exists(temp_file):
                os.remove(temp_file)
        except OSError:
            pass

        return text if text else None

