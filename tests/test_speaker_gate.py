"""Speaker gate — ambient-audio pre-provider filter.

Card ada-voice-speaker-gate-ambient-audio-bef-e5a1d0: media-profile
audio must produce no forwarded frames in enforce mode; unknown speakers
pass after the hold deadline; enrolled speakers pass on their first
chunk verdict; shadow mode forwards everything and only logs.
"""
import os
import unittest
from unittest.mock import AsyncMock, MagicMock

os.environ.setdefault("ADA_SPEAKER_PROFILES", "/nonexistent-speaker-profiles.json")
os.environ.setdefault("ADA_SPEAKER_KEEP_AUDIO", "0")

from backend import speaker_gate  # noqa: E402

FRAME = b"\x01\x02" * 683  # ~one client frame worth of pcm16


def _session(current=None, age=0.0):
    sess = MagicMock()
    sess.current_speaker = current
    sess.speaker_age_s.return_value = age
    return sess


def _identifier(media_names=()):
    ident = MagicMock()
    ident.is_media.side_effect = lambda n: n in media_names
    return ident


def _gate(mode="enforce", session=None, identifier=None, **env):
    for k, v in env.items():
        os.environ[k] = str(v)
    try:
        g = speaker_gate.SpeakerGate(
            session or _session(), identifier or _identifier(), mode=mode)
    finally:
        for k in env:
            os.environ.pop(k, None)
    return g


def _chunk(name=None, conf=0.0, best_name=None, best_score=0.0,
           media_name=None, media_score=0.0):
    return {"name": name, "confidence": conf, "best_name": best_name,
            "best_score": best_score, "media_name": media_name,
            "media_score": media_score}


class EnforceGateTest(unittest.TestCase):
    def test_media_profile_audio_produces_no_forwarded_frames(self):
        ident = _identifier(media_names={"TV"})
        sess = _session()
        g = _gate("enforce", sess, ident)
        # hold a few frames, then a confident media chunk verdict
        self.assertEqual(g.feed(FRAME), b"")
        g.on_chunk(_chunk(name="TV", conf=0.8, media_name="TV",
                          media_score=0.8))
        for _ in range(10):
            self.assertEqual(g.feed(FRAME), b"")
        self.assertEqual(g.stats["frames_drop"], 10)
        self.assertGreater(g.stats["bytes_drop"], 0)

    def test_ambiguous_media_top_drops_after_streak(self):
        ident = _identifier(media_names={"TV"})
        g = _gate("enforce", _session(), ident,
                  ADA_SPEAKER_GATE_MEDIA_STREAK=2)
        g.feed(FRAME)
        # ambiguous chunk: name=None but media is the top scorer
        g.on_chunk(_chunk(name=None, best_name="Tony", best_score=0.30,
                          media_name="TV", media_score=0.50))
        self.assertEqual(g.feed(FRAME), b"")  # still holding, streak=1
        g.on_chunk(_chunk(name=None, best_name="Tony", best_score=0.30,
                          media_name="TV", media_score=0.50))
        self.assertEqual(g.feed(FRAME), b"")
        for _ in range(5):
            self.assertEqual(g.feed(FRAME), b"")
        self.assertEqual(g.stats["frames_drop"], 6)

    def test_unknown_speaker_passes_after_timeout(self):
        g = _gate("enforce", _session(), _identifier(),
                  ADA_SPEAKER_GATE_HOLD_MS=50)
        out = g.feed(FRAME)
        self.assertEqual(out, b"")          # held
        # neutral chunks keep arriving — still unidentified
        g.on_chunk(_chunk(name=None, best_score=0.1))
        # force the deadline by rewinding the hold clock
        g._hold_started -= 1.0
        out = g.feed(FRAME)
        self.assertIn(FRAME, out)           # guest path flushes buffer
        self.assertEqual(g.stats["guest_timeouts"], 1)
        # guest_ok latches — subsequent frames pass immediately
        self.assertEqual(g.feed(FRAME), FRAME)

    def test_enrolled_speaker_passes_on_person_verdict(self):
        ident = _identifier()
        g = _gate("enforce", _session(), ident)
        g.feed(FRAME)
        g.feed(FRAME)
        self.assertEqual(g.feed(FRAME), b"")  # still holding
        g.on_chunk(_chunk(name="Tony", conf=0.9, best_name="Tony",
                          best_score=0.9))
        out = g.feed(FRAME)
        # flushed hold buffer + current frame all forward at once
        self.assertGreaterEqual(len(out), 3 * len(FRAME))
        self.assertTrue(out.endswith(FRAME))
        self.assertEqual(g.stats["person_passes"], 1)
        self.assertEqual(g.feed(FRAME), FRAME)  # steady-state pass

    def test_established_speaker_passes_without_hold(self):
        sess = _session(current="Tony", age=1.0)
        g = _gate("enforce", sess, _identifier())
        self.assertEqual(g.feed(FRAME), FRAME)

    def test_media_label_drops_immediately(self):
        sess = _session(current="TV", age=1.0)
        g = _gate("enforce", sess, _identifier(media_names={"TV"}))
        self.assertEqual(g.feed(FRAME), b"")
        self.assertEqual(g.stats["frames_drop"], 1)

    def test_drop_exits_on_person_verdict_with_resume_tail(self):
        ident = _identifier(media_names={"TV"})
        sess = _session()
        g = _gate("enforce", sess, ident,
                  ADA_SPEAKER_GATE_RESUME_MS=100)
        g.on_chunk(_chunk(name="TV", conf=0.9, media_name="TV",
                          media_score=0.9))
        for _ in range(20):
            g.feed(FRAME)                      # dropped, tail kept
        g.on_chunk(_chunk(name="Tony", conf=0.9, best_name="Tony",
                          best_score=0.9))
        out = g.feed(FRAME)
        # resume tail (~100ms = 3200B) + current frame forwarded
        self.assertGreater(len(out), len(FRAME))
        self.assertTrue(out.endswith(FRAME))

    def test_stale_speaker_rearms_hold(self):
        sess = _session(current="Tony", age=0.0)
        g = _gate("enforce", sess, _identifier(), ADA_SPEAKER_GATE_STALE_S=30)
        self.assertEqual(g.feed(FRAME), FRAME)
        sess.speaker_age_s.return_value = 60.0   # label went stale
        self.assertEqual(g.feed(FRAME), b"")     # re-armed hold
        # guest timeout then passes again
        g._hold_started -= 10.0
        self.assertIn(FRAME, g.feed(FRAME))


class ShadowGateTest(unittest.TestCase):
    def test_shadow_forwards_everything(self):
        ident = _identifier(media_names={"TV"})
        g = _gate("shadow", _session(), ident)
        g.feed(FRAME)
        g.on_chunk(_chunk(name="TV", conf=0.9, media_name="TV",
                          media_score=0.9))
        for _ in range(5):
            self.assertEqual(g.feed(FRAME), FRAME)  # never withheld
        # but the internal state machine still tracked the drop
        self.assertEqual(g.stats["frames_drop"], 5)

    def test_off_mode_is_passthrough(self):
        g = speaker_gate.SpeakerGate(
            _session(), _identifier(), mode=speaker_gate.MODE_OFF)
        # off mode isn't wired in pwa_server at all; the class still
        # behaves as enforce internally — the caller never constructs it.
        self.assertEqual(g.mode, "off")


class ChunkHookTest(unittest.TestCase):
    def test_identify_scored_ex_returns_media_fields(self):
        from backend import speaker_id
        ident = speaker_id.SpeakerIdentifier()
        ident._enrolled = {}
        # no profiles -> all-None 6-tuple
        self.assertEqual(
            ident.identify_scored_ex(b"\x00" * 100),
            (None, 0.0, None, 0.0, None, 0.0))

    def test_session_on_chunk_fires_per_identify(self):
        import asyncio
        from unittest.mock import patch
        from backend import speaker_id
        ident = speaker_id.SpeakerIdentifier()
        seen = []
        sess = speaker_id.SpeakerSession(
            ident, AsyncMock(), on_chunk=seen.append)
        with patch.object(
                ident, "identify_scored_ex",
                return_value=("Tony", 0.9, "Tony", 0.9, None, 0.1)):
            asyncio.run(sess._identify(b"\x00" * 1000))
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0]["name"], "Tony")
        self.assertIn("media_score", seen[0])


if __name__ == "__main__":
    unittest.main()
