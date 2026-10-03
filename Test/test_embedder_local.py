"""test_embedder_local.py -- in-process embeddings (ASTRA_EMBED_LOCAL) so ASTRA
needs no LM Studio for memory. Verifies routing, shape, and safe fallbacks (P5.5,
2026-07-22). embedder.py must import even without the openai package (local mode)."""
from __future__ import annotations

import os
import unittest

import embedder
from embedder import LocalEmbedder, _EMBEDDING_DIM


class _FakeST:
    """Stand-in SentenceTransformer: returns a fixed-width vector per text."""
    def __init__(self, dim=768):
        self.dim = dim
    def encode(self, texts, **kwargs):
        return [[float(len(t) % 7)] * self.dim for t in texts]


class _BoomST:
    def encode(self, texts, **kwargs):
        raise RuntimeError("cuda gone")


class LocalEmbedderRouting(unittest.TestCase):
    def _mk(self):
        e = LocalEmbedder()
        e._client = None          # simulate no LM Studio / no openai
        return e

    def test_local_mode_uses_in_process_model(self):
        e = self._mk()
        e._mode = "local"
        e._local_model = _FakeST(dim=768)
        out = e(["hello", "world!!"])
        self.assertEqual(len(out), 2)
        self.assertEqual(len(out[0]), 768)
        self.assertTrue(all(isinstance(x, float) for x in out[0]))

    def test_local_failure_falls_back_to_hash(self):
        e = self._mk()
        e._mode = "local"
        e._local_model = _BoomST()
        out = e(["x", "y"])
        self.assertEqual(len(out), 2)
        self.assertEqual(len(out[0]), _EMBEDDING_DIM)   # 384-dim hash stub

    def test_embed_query_single_string_local(self):
        e = self._mk()
        e._mode = "local"
        e._local_model = _FakeST(dim=768)
        vec = e.embed_query("a query")
        self.assertEqual(len(vec), 768)
        self.assertTrue(all(isinstance(x, float) for x in vec))

    def test_flag_off_does_not_load_local(self):
        old = os.environ.get("ASTRA_EMBED_LOCAL")
        os.environ["ASTRA_EMBED_LOCAL"] = "0"
        try:
            e = self._mk()
            self.assertFalse(e._try_load_local())
            self.assertIsNone(e._mode)
        finally:
            if old is None:
                os.environ.pop("ASTRA_EMBED_LOCAL", None)
            else:
                os.environ["ASTRA_EMBED_LOCAL"] = old

    def test_no_client_no_local_probes_to_hash(self):
        old = os.environ.get("ASTRA_EMBED_LOCAL")
        os.environ["ASTRA_EMBED_LOCAL"] = "0"
        try:
            e = self._mk()          # client None, local disabled
            out = e(["only text"])  # triggers probe
            self.assertEqual(e._mode, "hash")
            self.assertEqual(len(out[0]), _EMBEDDING_DIM)
        finally:
            if old is None:
                os.environ.pop("ASTRA_EMBED_LOCAL", None)
            else:
                os.environ["ASTRA_EMBED_LOCAL"] = old


if __name__ == "__main__":
    unittest.main()
