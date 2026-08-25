"""Add the ordering test: breath plays over the render, never after."""
import io
import py_compile

p = "Test/test_mouth_tone.py"
s = io.open(p, encoding="utf-8-sig").read()
old = "    def test_breath_is_her_reversed_h(self):"
assert s.count(old) == 1
new = '''    def test_breath_masks_the_render_gap(self):
        import time as _t
        import types
        sr = 22050
        events = []
        m = self.m
        m._rate = sr
        m.base_path = tempfile.mkdtemp()
        m.piper_bin = __file__          # existence checks only
        m.model = __file__
        m.output_file = os.path.join(m.base_path, "clause.wav")
        m._pitch_now = 0.0

        def fake_render(self, text):
            _t.sleep(0.05)
            events.append("render")

        def fake_play(self, path):
            events.append("play:" + os.path.basename(path))
            return 0.1

        def fake_breath(self, kind, s_r):
            return np.ones(int(s_r * 0.2), dtype=np.float32) * 0.05
        m._speak_file = types.MethodType(fake_render, m)
        m._play_wav = types.MethodType(fake_play, m)
        m._breath_pcm = types.MethodType(fake_breath, m)

        # a fresh utterance owes no breath
        m._last_end_t = 0.0
        m._last_end_kind = ""
        m._speak_locked("First thought,")
        self.assertEqual(events, ["render", "play:clause.wav"])
        self.assertEqual(m._last_end_kind, "short")
        events.clear()
        # at the join, the breath rides OVER the render, never after it
        m._speak_locked("second thought.")
        self.assertIn("play:astra_breath_short.wav", events)
        self.assertLess(events.index("play:astra_breath_short.wav"),
                        events.index("play:clause.wav"))
        self.assertEqual(m._last_end_kind, "full")

    def test_breath_is_her_reversed_h(self):'''
s = s.replace(old, new)
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
py_compile.compile(p, doraise=True)
print("ordering test in")
