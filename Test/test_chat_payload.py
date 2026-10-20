import logging, os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import chat_payload as cp

class T(unittest.TestCase):
    def setUp(self): os.environ.pop("ASTRA_CHAT_PAYLOAD_COERCE", None)
    def test_string(self): self.assertEqual(cp.message_text({"text": " hi "}), ("hi", None))
    def test_message_key(self): self.assertEqual(cp.message_text({"message": "yo"}), ("yo", None))
    def test_dict_value(self): self.assertEqual(cp.message_text({"text": {"value": "hi"}}), ("hi", None))
    def test_dict_nested(self):
        self.assertEqual(cp.message_text({"text": {"message": {"content": [{"text": "a"}, "b"]}}}), ("a b", None))
    def test_list_join(self): self.assertEqual(cp.message_text({"text": ["how", 2, None, "you"]}), ("how 2 you", None))
    def test_number(self): self.assertEqual(cp.message_text({"text": 42}), ("42", None))
    def test_falls_back_to_message(self): self.assertEqual(cp.message_text({"text": {"x": 1}, "message": "ok"}), ("ok", None))
    def test_no_text_400(self):
        t, e = cp.message_text({"text": {"other": "secret-value"}}); self.assertEqual(t, ""); self.assertTrue(e)
    def test_non_object_body(self): self.assertTrue(cp.message_text(["x"])[1])
    def test_empty_left_to_route(self): self.assertEqual(cp.message_text({}), ("", None))
    def test_log_has_no_values(self):
        with self.assertLogs("CHAT_PAYLOAD", level="INFO") as lg:
            cp.message_text({"text": {"value": "secret-hi", "pw": "secret-pw"}})
            cp.message_text({"text": {"pw": "secret-pw"}})
        joined = "\n".join(lg.output)
        self.assertIn("[CHAT_PAYLOAD]", joined); self.assertIn("pw", joined); self.assertNotIn("secret", joined)
    def test_switch_off_old_behaviour(self):
        os.environ["ASTRA_CHAT_PAYLOAD_COERCE"] = "0"
        self.assertEqual(cp.message_text({"text": " a "}), ("a", None))
        with self.assertRaises(AttributeError): cp.message_text({"text": {"v": 1}})

    def test_line_reaches_the_astra_logger(self):
        import log as astra_log
        import log_bridge
        seen = []

        class Fake:
            def info(self, text): seen.append(("info", text))
            def warning(self, text): seen.append(("warning", text))
        self.assertIsInstance(cp.log, log_bridge._Bridge)
        real = astra_log.get_logger
        astra_log.get_logger = lambda name: (seen.append(("name", name)), Fake())[1]
        cp.log._astra = None
        try:
            cp.message_text({"text": {"value": "secret-hi"}})
            cp.message_text({"text": {"pw": "secret-pw"}})
        finally:
            astra_log.get_logger = real
            cp.log._astra = None
        self.assertIn(("name", "CHAT_PAYLOAD"), seen)
        lines = [t for k, t in seen if k != "name"]
        self.assertTrue(any(l.startswith("[CHAT_PAYLOAD] coerced") for l in lines))
        self.assertTrue(any(l.startswith("[CHAT_PAYLOAD] no text") for l in lines))
        self.assertFalse(any("secret" in l for l in lines))


if __name__ == "__main__": unittest.main()
