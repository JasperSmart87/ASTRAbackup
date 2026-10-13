# -*- coding: utf-8 -*-
"""An offline DAVE group simulator: real davey sessions in a real MLS group, no Discord.

Why it exists.  VOICE_PLAN section 0 says DAVE correctness "is a live-only test" because
davey's own tests use canned proposal bytes signed by a fixed external sender whose private key
nobody has, and a single session cannot decrypt its own frames (davey creates no decryptor for
the local user: `encrypt_opus` then `decrypt(own id)` raises NoDecryptorForUser; experiment
exp1 of builder V).  The missing piece is only the SERVER side of the handshake: the voice
gateway is the MLS "external sender" that signs the Add proposals.  Nothing stops us from
being that server: this module generates our own P-256 key, serialises the ExternalSender the
way davey expects (layout read off davey's canned test bytes and checked against the canned
signature, see test_dave_guard_real.py), signs Add proposals for the key packages of real davey
sessions, and then drives the genuine commit/welcome exchange.  The result is a group in which
one session encrypts with `encrypt_opus` and ANOTHER session decrypts with `decrypt(sender id)`:
the exact calls the receive path makes live, with real ciphertext (AES-GCM, hash ratchet,
0xFA 0xFA trailer), real epoch changes, real passthrough rules.

What it does NOT prove: that Discord's servers and clients behave the same way (transition
timing, op ordering, what a real client sends at speech onset).  That stays a live test.

Pure Python, no third-party crypto: ECDSA P-256 over big integers (a handful of signatures per
group, a few milliseconds each).  Test support only; never imported by the runtime.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
from typing import Dict, Iterable, List, Optional, Tuple

import davey

# ---------------------------------------------------------------- P-256 / ECDSA (RFC 6979 style k)

_P = 0xFFFFFFFF00000001000000000000000000000000FFFFFFFFFFFFFFFFFFFFFFFF
_N = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
_A = _P - 3
_B = 0x5AC635D8AA3A93E7B3EBBD55769886BC651D06B0CC53B0F63BCE3C3E27D2604B
_G = (
    0x6B17D1F2E12C4247F8BCE6E563A440F277037D812DEB33A0F4A13945D898C296,
    0x4FE342E2FE1A7F9B8EE7EB4A7C0F9E162BCE33576B315ECECBB6406837BF51F5,
)
Point = Optional[Tuple[int, int]]


def _add(p1: Point, p2: Point) -> Point:
    if p1 is None:
        return p2
    if p2 is None:
        return p1
    x1, y1 = p1
    x2, y2 = p2
    if x1 == x2 and (y1 + y2) % _P == 0:
        return None
    if p1 == p2:
        m = (3 * x1 * x1 + _A) * pow(2 * y1, -1, _P) % _P
    else:
        m = (y2 - y1) * pow(x2 - x1, -1, _P) % _P
    x3 = (m * m - x1 - x2) % _P
    return x3, (m * (x1 - x3) - y1) % _P


def _mul(k: int, pt: Point) -> Point:
    r: Point = None
    while k:
        if k & 1:
            r = _add(r, pt)
        pt = _add(pt, pt)
        k >>= 1
    return r


def public_key(d: int) -> bytes:
    """Uncompressed SEC1 point, 65 bytes: 04 || X || Y."""
    x, y = _mul(d, _G)  # type: ignore[misc]
    return b"\x04" + x.to_bytes(32, "big") + y.to_bytes(32, "big")


def _der_int(v: int) -> bytes:
    b = v.to_bytes((v.bit_length() + 8) // 8, "big")  # a leading 0x00 when the top bit is set
    return b"\x02" + bytes([len(b)]) + b


def ecdsa_sign(d: int, message: bytes) -> bytes:
    """ECDSA P-256 / SHA-256, DER signature (what MLS carries for ciphersuite 2)."""
    z = int.from_bytes(hashlib.sha256(message).digest(), "big")
    while True:
        # deterministic-enough nonce: HMAC of the key and the message plus fresh randomness
        k = int.from_bytes(hmac.new(d.to_bytes(32, "big"), message + secrets.token_bytes(16), hashlib.sha256).digest(), "big") % _N
        if k == 0:
            continue
        x, _y = _mul(k, _G)  # type: ignore[misc]
        r = x % _N
        if r == 0:
            continue
        s = pow(k, -1, _N) * (z + r * d) % _N
        if s == 0:
            continue
        body = _der_int(r) + _der_int(s)
        return b"\x30" + bytes([len(body)]) + body


def _parse_der_sig(sig: bytes) -> Tuple[int, int]:
    assert sig[0] == 0x30 and sig[1] == len(sig) - 2, "not a DER ECDSA signature"
    i = 2
    out = []
    for _ in range(2):
        assert sig[i] == 0x02
        n = sig[i + 1]
        out.append(int.from_bytes(sig[i + 2:i + 2 + n], "big"))
        i += 2 + n
    return out[0], out[1]


def ecdsa_verify(pub: bytes, message: bytes, sig: bytes) -> bool:
    if len(pub) != 65 or pub[0] != 4:
        return False
    q = (int.from_bytes(pub[1:33], "big"), int.from_bytes(pub[33:], "big"))
    try:
        r, s = _parse_der_sig(sig)
    except AssertionError:
        return False
    if not (1 <= r < _N and 1 <= s < _N):
        return False
    z = int.from_bytes(hashlib.sha256(message).digest(), "big")
    w = pow(s, -1, _N)
    pt = _add(_mul(z * w % _N, _G), _mul(r * w % _N, q))
    return pt is not None and pt[0] % _N == r


# ---------------------------------------------------------------- TLS presentation language bits

def varint(n: int) -> bytes:
    """QUIC-style variable-length integer used by MLS for vector lengths."""
    if n < 1 << 6:
        return bytes([n])
    if n < 1 << 14:
        return (0x4000 | n).to_bytes(2, "big")
    if n < 1 << 30:
        return (0x80000000 | n).to_bytes(4, "big")
    raise ValueError("vector too long")


def opaque(b: bytes) -> bytes:
    return varint(len(b)) + b


class Reader:
    """Tiny TLS reader, enough to take davey's canned messages apart in the tests."""

    def __init__(self, b: bytes) -> None:
        self.b, self.i = b, 0

    def take(self, n: int) -> bytes:
        v = self.b[self.i:self.i + n]
        assert len(v) == n, "short read"
        self.i += n
        return v

    def u8(self) -> int:
        return self.take(1)[0]

    def u16(self) -> int:
        return int.from_bytes(self.take(2), "big")

    def u32(self) -> int:
        return int.from_bytes(self.take(4), "big")

    def u64(self) -> int:
        return int.from_bytes(self.take(8), "big")

    def varint(self) -> int:
        first = self.b[self.i]
        n = {0: 1, 1: 2, 2: 4}[first >> 6]
        v = int.from_bytes(self.take(n), "big") & ((1 << (8 * n - 2)) - 1)
        return v

    def opaque(self) -> bytes:
        return self.take(self.varint())

    def rest(self) -> bytes:
        return self.b[self.i:]


def sign_content(label: str, content: bytes) -> bytes:
    """RFC 9420 5.1.2 SignWithLabel input: SignContent{ "MLS 1.0 " + label, content }."""
    return opaque(b"MLS 1.0 " + label.encode()) + opaque(content)


# ---------------------------------------------------------------- the simulated voice server

class ExternalSender:
    """Plays the voice gateway: owns the key that signs proposals and the ExternalSender blob."""

    def __init__(self, d: Optional[int] = None) -> None:
        self.d = d if d is not None else (secrets.randbelow(_N - 1) + 1)
        self.pub = public_key(self.d)

    @property
    def data(self) -> bytes:
        """For DaveSession.set_external_sender: signature_key<V> + Credential(basic, identity 0x00)."""
        return opaque(self.pub) + (1).to_bytes(2, "big") + opaque(b"\x00")

    def framed_content(self, channel_id: int, epoch: int, key_package: bytes) -> bytes:
        return (
            opaque(channel_id.to_bytes(8, "big"))  # group_id is the channel id
            + epoch.to_bytes(8, "big")
            + bytes([2]) + (0).to_bytes(4, "big")  # sender: external, index 0
            + opaque(b"")  # authenticated_data
            + bytes([2])  # content_type: proposal
            + (1).to_bytes(2, "big")  # proposal_type: add
            + key_package
        )

    def add_proposal_message(self, channel_id: int, epoch: int, key_package: bytes) -> bytes:
        content = self.framed_content(channel_id, epoch, key_package)
        tbs = (1).to_bytes(2, "big") + (1).to_bytes(2, "big") + content  # version, wire_format public_message
        sig = ecdsa_sign(self.d, sign_content("FramedContentTBS", tbs))
        return (1).to_bytes(2, "big") + (1).to_bytes(2, "big") + content + opaque(sig)

    def add_proposals(self, channel_id: int, epoch: int, key_packages: Iterable[bytes]) -> bytes:
        """The payload davey's process_proposals(append, ...) takes (a vector of proposal messages)."""
        return opaque(b"".join(self.add_proposal_message(channel_id, epoch, kp) for kp in key_packages))


class DaveGroup:
    """A real MLS group of real davey sessions.  Members are added one at a time, as Discord does.

    `sessions[user_id]` is a davey.DaveSession in state `active` once the member has processed
    its welcome (or, for the committer, its own commit).
    """

    def __init__(self, channel_id: int = 927310423890473011, external_sender: Optional[ExternalSender] = None) -> None:
        self.channel_id = channel_id
        self.server = external_sender or ExternalSender()
        self.sessions: Dict[int, davey.DaveSession] = {}
        self.order: List[int] = []

    def _new_session(self, user_id: int) -> Tuple["davey.DaveSession", bytes]:
        s = davey.DaveSession(1, user_id, self.channel_id)
        s.set_external_sender(self.server.data)
        return s, s.get_serialized_key_package()

    def add_member(self, user_id: int) -> "davey.DaveSession":
        """Add `user_id`: the first member founds the group, later ones join through a commit."""
        if user_id in self.sessions:
            raise ValueError("already a member")
        sess, kp = self._new_session(user_id)
        if not self.order:
            self.sessions[user_id] = sess
            self.order.append(user_id)
            return sess  # a group of one: pending, cannot encrypt yet (as on Discord)
        committer = self.sessions[self.order[0]]
        epoch = committer.epoch
        if committer.status == davey.SessionStatus.pending:
            # the founder has not committed yet: this Add is the first proposal at epoch 0
            epoch = 0
        proposals = self.server.add_proposals(self.channel_id, epoch, [kp])
        cw = committer.process_proposals(davey.ProposalsOperationType.append, proposals)
        if cw is None:
            raise RuntimeError("process_proposals returned no commit")
        # every existing member processes the commit (the committer too: MLS_ANNOUNCE_COMMIT_TRANSITION).
        # The commit refers to the proposals by reference, so the other members must hold the same
        # proposals first: on Discord op 27 reaches everybody and each davey session answers it
        # with a commit of its own that is discarded when the winning commit arrives.
        committer.process_commit(cw.commit)
        for uid in self.order[1:]:
            other = self.sessions[uid]
            other.process_proposals(davey.ProposalsOperationType.append, proposals)
            other.process_commit(cw.commit)
        # the new member joins through the welcome
        sess.process_welcome(cw.welcome)
        self.sessions[user_id] = sess
        self.order.append(user_id)
        return sess

    def session(self, user_id: int) -> "davey.DaveSession":
        return self.sessions[user_id]
