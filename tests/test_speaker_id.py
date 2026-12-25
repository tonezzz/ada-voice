"""Speaker-ID guards — contamination guard on enroll, margin rule on identify.

Regression for the KK-poisoning bug: a borderline misidentification
(Tony→KK at 51%) followed by ada_enroll_speaker overwrote KK's embedding
with Tony's voice, making every later session worse.
"""
import os
import unittest
from unittest.mock import patch

import numpy as np

os.environ.setdefault("ADA_SPEAKER_PROFILES", "/nonexistent-speaker-profiles.json")
os.environ.setdefault("ADA_SPEAKER_KEEP_AUDIO", "0")

from backend import speaker_id  # noqa: E402


def _vec(seed: int, dim: int = 192) -> np.ndarray:
    rng = np.random.default_rng(seed)
    v = rng.standard_normal(dim).astype(np.float32)
    return v / np.linalg.norm(v)


class IdentifyMarginTest(unittest.TestCase):
    def setUp(self):
        self.ident = speaker_id.SpeakerIdentifier()
        self.ident._enrolled = {}

    def _audio(self, v: np.ndarray) -> bytes:
        return b"\x00" * 1000

    def _stub_emb(self, v: np.ndarray):
        return patch.object(self.ident, "_compute_embedding", return_value=v)

    def test_clear_winner_identified(self):
        tony, kk = _vec(1), _vec(2)
        self.ident._enrolled = {"Tony": tony, "KK": kk}
        near_tony = tony + 0.01 * _vec(3)
        near_tony /= np.linalg.norm(near_tony)
        with self._stub_emb(near_tony):
            name, score = self.ident.identify(self._audio(near_tony))
        self.assertEqual(name, "Tony")
        self.assertGreaterEqual(score, 0.45)

    def test_ambiguous_scores_unrecognized(self):
        # Two near-identical centroids: winner-take-all would pick one at
        # random; the margin rule must return None instead.
        shared = _vec(4)
        tony = shared + 0.001 * _vec(5)
        kk = shared + 0.002 * _vec(6)
        tony /= np.linalg.norm(tony)
        kk /= np.linalg.norm(kk)
        self.ident._enrolled = {"Tony": tony, "KK": kk}
        with self._stub_emb(shared):
            name, score = self.ident.identify(self._audio(shared))
        self.assertIsNone(name)

    def test_below_threshold_unrecognized(self):
        self.ident._enrolled = {"Tony": _vec(7)}
        far = _vec(8)  # orthogonal-ish
        with self._stub_emb(far):
            name, score = self.ident.identify(self._audio(far))
        self.assertIsNone(name)
        self.assertLess(score, speaker_id.DEFAULT_THRESHOLD)


class MediaSinkTest(unittest.TestCase):
    """media:true profiles are noise sinks — they may win only when no
    person is within MIN_MARGIN (regression: Tony matched 'NewSpeaker'
    media profile 0.48 and Ada muted him as ambient audio)."""

    def setUp(self):
        self.ident = speaker_id.SpeakerIdentifier()
        self.ident._enrolled = {}
        self.ident._metadata = {}

    def _media(self, name: str, v: np.ndarray) -> None:
        self.ident._enrolled[name] = v
        self.ident._metadata[name] = {"media": True}

    def test_confident_person_beats_media_within_margin(self):
        # Person 0.50, media 0.52 — person wins (media can't shadow a
        # confident person match).
        person = _vec(10)
        media = _vec(10) + 0.02 * _vec(11)
        media /= np.linalg.norm(media)
        self.ident._enrolled = {"Tony": person}
        self._media("NewSpeaker", media)
        with patch.object(self.ident, "_compute_embedding", return_value=person):
            name, score = self.ident.identify(b"\x00" * 1000)
        self.assertEqual(name, "Tony")

    def test_media_wins_when_no_person_close(self):
        # Genuine TV audio: media sink >> any person → media verdict so
        # the session mutes it as ambient.
        media = _vec(12)
        person = _vec(13)
        self.ident._enrolled = {"Tony": person}
        self._media("NewSpeaker", media)
        near_media = media + 0.005 * _vec(14)
        near_media /= np.linalg.norm(near_media)
        with patch.object(self.ident, "_compute_embedding", return_value=near_media):
            name, score = self.ident.identify(b"\x00" * 1000)
        self.assertEqual(name, "NewSpeaker")

    def test_media_and_person_both_weak_unrecognized(self):
        media = _vec(15)
        person = _vec(16)
        self.ident._enrolled = {"Tony": person}
        self._media("NewSpeaker", media)
        far = _vec(17)
        with patch.object(self.ident, "_compute_embedding", return_value=far):
            name, score = self.ident.identify(b"\x00" * 1000)
        self.assertIsNone(name)

    def test_person_below_threshold_within_media_margin_unrecognized(self):
        # person and media both sub-threshold and close — nobody
        # confident → None, NOT the media label (a real near-miss person
        # must not be muted as ambient).
        person = _vec(18)
        media = _vec(19)
        self.ident._enrolled = {"Tony": person}
        self._media("NewSpeaker", media)
        half = person + media + 3.0 * _vec(20)  # ~0.3 cosine to both
        half /= np.linalg.norm(half)
        with patch.object(self.ident, "_compute_embedding", return_value=half):
            name, score = self.ident.identify(b"\x00" * 1000)
        self.assertIsNone(name)


class EnrollContaminationGuardTest(unittest.TestCase):
    def setUp(self):
        self.ident = speaker_id.SpeakerIdentifier()
        self.ident._enrolled = {}
        self.ident._metadata = {}

    def test_enroll_refuses_other_speakers_voice(self):
        tony = _vec(10)
        self.ident._enrolled = {"Tony": tony}
        # Enrolling Tony-like audio as 'KK' must refuse (the KK-poisoning bug).
        with patch.object(self.ident, "_compute_embedding", return_value=tony), \
             self.assertRaises(ValueError) as ctx:
            self.ident.enroll("KK", b"\x00" * 1000)
        self.assertIn("Tony", str(ctx.exception))
        self.assertNotIn("KK", self.ident._enrolled)

    def test_enroll_same_name_ok(self):
        tony = _vec(11)
        self.ident._enrolled = {"Tony": tony}
        new = tony + 0.02 * _vec(12)
        new /= np.linalg.norm(new)
        with patch.object(self.ident, "_compute_embedding", return_value=new), \
             patch.object(self.ident, "_save_enrolled"):
            out = self.ident.enroll("Tony", b"\x00" * 2000)
        self.assertEqual(out["name"], "Tony")

    def test_enroll_refuses_placeholder_name(self):
        # Regression: the model enrolled a real speaker (KK) as 'Guest'
        # when she didn't state a name — she then matched the sandbox
        # guest identity instead of being asked her name.
        for placeholder in ("Guest", "guest", "Unknown", "Test"):
            with patch.object(self.ident, "_compute_embedding", return_value=_vec(15)), \
                 self.assertRaises(ValueError):
                self.ident.enroll(placeholder, b"\x00" * 1000)
        self.assertNotIn("Guest", self.ident._enrolled)

    def test_enroll_unknown_voice_ok(self):
        self.ident._enrolled = {"Tony": _vec(13)}
        with patch.object(self.ident, "_compute_embedding", return_value=_vec(14)), \
             patch.object(self.ident, "_save_enrolled"):
            out = self.ident.enroll("KK", b"\x00" * 2000)
        self.assertEqual(out["name"], "KK")
        self.assertIn("KK", self.ident._enrolled)

    def test_reenroll_merges_samples(self):
        tony = _vec(20)
        self.ident._enrolled = {"Tony": tony.copy()}
        self.ident._metadata = {"Tony": {"samples": 1}}
        near = tony + 0.02 * _vec(21)
        near /= np.linalg.norm(near)
        with patch.object(self.ident, "_compute_embedding", return_value=near), \
             patch.object(self.ident, "_save_enrolled"):
            out = self.ident.enroll("Tony", b"\x00" * 2000)
        self.assertEqual(out["samples"], 2)
        # Merged print stays unit-norm and closer to the new sample than
        # the old print alone was.
        merged = self.ident._enrolled["Tony"]
        self.assertAlmostEqual(float(np.linalg.norm(merged)), 1.0, places=4)
        self.assertGreater(
            speaker_id._cosine_similarity(merged, near),
            speaker_id._cosine_similarity(tony, near),
        )

    def test_reenroll_refuses_foreign_voice(self):
        self.ident._enrolled = {"Tony": _vec(22)}
        self.ident._metadata = {"Tony": {"samples": 1}}
        with patch.object(self.ident, "_compute_embedding", return_value=_vec(23)), \
             self.assertRaises(ValueError):
            self.ident.enroll("Tony", b"\x00" * 2000)
        self.assertEqual(self.ident._metadata["Tony"]["samples"], 1)


class MultiPrintTest(unittest.TestCase):
    """Schema v2: per-sample prints, scoring modes, outlier pruning."""

    def setUp(self):
        self.ident = speaker_id.SpeakerIdentifier()
        self.ident._enrolled = {}
        self.ident._prints = {}
        self.ident._metadata = {}

    def _enroll_with(self, name: str, v: np.ndarray) -> dict:
        with patch.object(self.ident, "_compute_embedding", return_value=v), \
             patch.object(self.ident, "_save_enrolled"):
            return self.ident.enroll(name, b"\x00" * 2000)

    def test_enroll_accumulates_prints(self):
        self._enroll_with("Tony", _vec(30))
        self._enroll_with("Tony", _vec(30) + 0.01 * _vec(31))
        self.assertEqual(len(self.ident._prints["Tony"]), 2)
        self.assertEqual(self.ident._metadata["Tony"]["samples"], 2)

    def test_v1_centroid_migrates_into_prints(self):
        self.ident._enrolled = {"Tony": _vec(32)}
        self.ident._metadata = {"Tony": {"samples": 1}}
        near = _vec(32) + 0.01 * _vec(33)
        near /= np.linalg.norm(near)
        self._enroll_with("Tony", near)
        self.assertEqual(len(self.ident._prints["Tony"]), 2)
        self.assertEqual(self.ident._metadata["Tony"]["samples"], 2)

    def test_prune_drops_outlier_not_newest(self):
        base = _vec(34)
        with patch.dict(os.environ, {"ADA_SPEAKER_MAX_PRINTS": "3"}):
            for i in range(3):
                v = base + 0.01 * i * _vec(35)
                v /= np.linalg.norm(v)
                self._enroll_with("Tony", v)
            # A stale/mis-mic'd print already in the store (the guard would
            # refuse it as a fresh enroll — pruning exists to evict these).
            outlier = _vec(36)
            self.ident._prints["Tony"].append(outlier)
            self.ident._enrolled["Tony"] = speaker_id._centroid(
                self.ident._prints["Tony"])
            near = base + 0.01 * _vec(37)
            near /= np.linalg.norm(near)
            self._enroll_with("Tony", near)
        sims = [speaker_id._cosine_similarity(p, outlier)
                for p in self.ident._prints["Tony"]]
        self.assertTrue(all(s < 0.5 for s in sims))
        self.assertEqual(len(self.ident._prints["Tony"]), 3)

    def _orth(self, n: int = 3, dim: int = 192):
        q, _ = np.linalg.qr(np.random.default_rng(50).standard_normal((dim, n)))
        return [q[:, i].astype(np.float32) for i in range(n)]

    def test_merge_below_identify_threshold_ok(self):
        # OPS-0746: a genuine clip at ~0.4 vs a sparse 1-print profile must
        # merge — the old 0.45 own-voice bar starved sparse profiles.
        a, b, _ = self._orth(3)
        self.ident._enrolled = {"Tony": a}
        self.ident._prints = {"Tony": [a]}
        self.ident._metadata = {"Tony": {"samples": 1}}
        clip = 0.40 * a + (1 - 0.40 ** 2) ** 0.5 * b
        self._enroll_with("Tony", clip)
        self.assertEqual(len(self.ident._prints["Tony"]), 2)
        self.assertEqual(self.ident._metadata["Tony"]["samples"], 2)

    def test_merge_refuses_when_closer_to_other(self):
        # The lowered bar must not absorb a clip that is nearer a foreign
        # print than the speaker's own — own must beat best_other.
        a, k, z = self._orth(3)
        self.ident._enrolled = {"Tony": a, "KK": k}
        self.ident._prints = {"Tony": [a], "KK": [k]}
        self.ident._metadata = {"Tony": {"samples": 1}, "KK": {"samples": 1}}
        clip = 0.35 * a + 0.42 * k + (1 - 0.35 ** 2 - 0.42 ** 2) ** 0.5 * z
        with self.assertRaises(ValueError):
            self._enroll_with("Tony", clip)
        self.assertEqual(len(self.ident._prints["Tony"]), 1)

    def test_score_modes(self):
        a, b = _vec(40), _vec(41)
        self.ident._enrolled = {"Tony": speaker_id._centroid([a, b])}
        self.ident._prints = {"Tony": [a, b]}
        with patch.object(self.ident, "_compute_embedding", return_value=a), \
             patch.dict(os.environ, {"ADA_SPEAKER_SCORE": "max"}):
            _, sc_max = self.ident.identify(b"\x00" * 1000)
        with patch.object(self.ident, "_compute_embedding", return_value=a), \
             patch.dict(os.environ, {"ADA_SPEAKER_SCORE": "centroid"}):
            _, sc_c = self.ident.identify(b"\x00" * 1000)
        self.assertGreater(sc_max, sc_c)  # exact print beats the centroid

    def test_media_flag_roundtrip(self):
        import json, tempfile
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "p.json")
            self.ident._profiles_path = speaker_id.Path(path)
            self.ident._enrolled = {"TV": _vec(50)}
            self.ident._prints = {"TV": [_vec(50)]}
            self.ident._metadata = {"TV": {"media": True, "samples": 1}}
            self.ident._save_enrolled()
            data = json.loads(open(path).read())
            self.assertTrue(data["TV"]["media"])
            self.assertEqual(len(data["TV"]["prints"]), 1)


class SpeakerSwitchHysteresisTest(unittest.IsolatedAsyncioTestCase):
    """SpeakerSession must not flip identity on a single borderline chunk —
    the 2026-09-27 log showed กุ้ง↔NewSpeaker alternating every ~15 s at
    46-64 % confidence. Consecutive wins are required to change an
    established speaker AND to set the first label (no confident single-
    chunk bypass — 2026-10-03 e564b39502 stamped a Tony session as guest
    on one 84% junk hit)."""

    async def _run(self, sequence):
        ident = speaker_id.SpeakerIdentifier()
        calls = []
        async def on_ident(name, conf):
            calls.append(name)
        sess = speaker_id.SpeakerSession(ident, on_ident)
        for name, conf in sequence:
            with patch.object(ident, "identify_scored_ex",
                              return_value=(name, conf, name, conf, None, 0.0)):
                await sess._identify(b"\x00" * 1000)
        return calls, sess.current_speaker

    async def test_single_outlier_does_not_switch(self):
        calls, cur = await self._run([
            ("Tony", 0.9), ("Tony", 0.9),   # establishes Tony
            ("Kung", 0.6),                  # one borderline flip attempt
            ("Tony", 0.8),                  # back to Tony
        ])
        self.assertEqual(calls, ["Tony"])
        self.assertEqual(cur, "Tony")

    async def test_two_consecutive_switch(self):
        calls, cur = await self._run([
            ("Tony", 0.9), ("Tony", 0.9),
            ("Kung", 0.6), ("Kung", 0.65),  # sustained second speaker
        ])
        self.assertEqual(calls, ["Tony", "Kung"])
        self.assertEqual(cur, "Kung")

    async def test_alternating_flips_never_commit(self):
        calls, cur = await self._run([
            ("Tony", 0.9), ("Tony", 0.9),
            ("Kung", 0.6), ("Tony", 0.7),
            ("Kung", 0.62), ("Tony", 0.75),
        ])
        self.assertEqual(calls, ["Tony"])
        self.assertEqual(cur, "Tony")

    async def test_first_identification_needs_streak(self):
        # No confidence bypass on the FIRST label either — 2026-10-03
        # session e564b39502: one junk chunk hit "KK" at 84% on a Tony
        # session and the guest gate demanded confirmations all call.
        calls, cur = await self._run([("KK", 0.7), ("KK", 0.75)])
        self.assertEqual(calls, ["KK"])
        self.assertEqual(cur, "KK")

    async def test_confident_single_first_hit_does_not_label(self):
        calls, cur = await self._run([("KK", 0.84)])
        self.assertEqual(calls, [])
        self.assertIsNone(cur)

    async def test_confident_first_hit_then_miss_never_labels(self):
        calls, cur = await self._run([("KK", 0.84), (None, 0.3), ("Tony", 0.9)])
        self.assertEqual(calls, [])
        self.assertIsNone(cur)

    async def test_miss_resets_pending_switch(self):
        calls, cur = await self._run([
            ("Tony", 0.9), ("Tony", 0.9),
            ("Kung", 0.6),            # pending Kung=1
            (None, 0.4),              # miss resets
            ("Kung", 0.6),            # back to 1 — still not enough
            ("Tony", 0.8),
        ])
        self.assertEqual(calls, ["Tony"])
        self.assertEqual(cur, "Tony")


if __name__ == "__main__":
    unittest.main()


class CaptureBridgeTest(unittest.IsolatedAsyncioTestCase):
    """Mic-capture bridge (card ada-speech-capture-degraded): once feed()
    has run, enroll_from_buffer must have real audio — the "capture
    bridge may be dead" diagnostic is only honest when nothing ever
    arrived on the session (e.g. a text-only relay, or a provider the
    reconnect path failed to re-link)."""

    async def _sess(self, ident):
        async def _noop(name, conf):
            return None
        return speaker_id.SpeakerSession(ident, _noop)

    async def test_fed_session_enrolls_with_audio(self):
        ident = speaker_id.SpeakerIdentifier()
        ident._enrolled, ident._prints, ident._metadata = {}, {}, {}
        sess = await self._sess(ident)
        # One MIN_CHUNK of non-zero PCM16 (rms >> SILENCE_RMS): identify
        # misses (no enrolled profiles) so the voiced chunk accrues in
        # _pending_voice for the enroll.
        voiced = b"\x11\x22" * (speaker_id.MIN_CHUNK_BYTES // 2)
        await sess.feed(voiced)
        if sess._task is not None:
            await sess._task
        with patch.object(ident, "_compute_embedding",
                          return_value=_vec(9)), \
                patch.object(ident, "_save_enrolled"):
            out = sess.enroll_from_buffer("Tony")
        self.assertGreater(out["duration_s"], 0)
        self.assertEqual(out["name"], "Tony")

    async def test_unfed_session_reports_bridge_diag(self):
        ident = speaker_id.SpeakerIdentifier()
        ident._enrolled, ident._prints, ident._metadata = {}, {}, {}
        sess = await self._sess(ident)
        with self.assertRaises(ValueError) as ctx:
            sess.enroll_from_buffer("Tony")
        self.assertIn("capture bridge may be dead", str(ctx.exception))


class AutoLearnQuarantineTest(unittest.TestCase):
    """Foreign-print gate + quarantine flag (card
    speaker-auto-learn-quarantine, hybrid option): auto_learn refuses a
    chunk whose best cosine against ANY print of ANY OTHER enrolled
    profile reaches AUTO_LEARN_FOREIGN_MIN or beats the speaker's own
    best print; QUARANTINE_REFUSALS consecutive refusals auto-set
    meta[quarantined] and fire on_quarantine."""

    def setUp(self):
        self.ident = speaker_id.SpeakerIdentifier()
        self.ident._enrolled = {}
        self.ident._prints = {}
        self.ident._metadata = {}
        self._save = patch.object(self.ident, "_save_enrolled")
        self._save.start()
        self.addCleanup(self._save.stop)
        self.events = []
        self.ident.on_quarantine = self.events.append

    def _setup_profiles(self):
        tony, kk = _vec(70), _vec(71)
        self.ident._enrolled = {"Tony": tony, "KK": kk}
        self.ident._prints = {"Tony": [tony], "KK": [kk]}
        self.ident._metadata = {"Tony": {"samples": 1},
                                "KK": {"samples": 1}}

    def _learn(self, emb):
        with patch.object(self.ident, "_compute_embedding",
                          return_value=emb):
            return self.ident.auto_learn("Tony", b"\x00" * 1000)

    def test_accepts_clean_own_voice(self):
        self._setup_profiles()
        emb = _vec(70) + 0.05 * _vec(72)
        emb /= np.linalg.norm(emb)
        self.assertTrue(self._learn(emb))
        self.assertEqual(len(self.ident._prints["Tony"]), 2)
        self.assertNotIn("learn_refusals", self.ident._metadata["Tony"])

    def test_refuses_foreign_print_at_floor(self):
        # own~0.76 clears the 0.60 learn floor, but KK's print sits at
        # ~0.66 — over AUTO_LEARN_FOREIGN_MIN — so the chunk is foreign
        # evidence, not Tony's voice.
        self._setup_profiles()
        t, k = _vec(70), _vec(71)
        emb = 0.75 * t + 0.65 * k
        emb /= np.linalg.norm(emb)
        before = len(self.ident._prints["Tony"])
        self.assertFalse(self._learn(emb))
        self.assertEqual(len(self.ident._prints["Tony"]), before)
        self.assertEqual(
            self.ident._metadata["Tony"]["learn_refusals"], 1)

    def test_refuses_when_other_beats_own(self):
        # With the foreign floor tuned high, best_other>=own is still a
        # refusal — the chunk is nearer a foreign print than the
        # speaker's own. Orthogonal prints keep the cosines exact.
        q, _ = np.linalg.qr(
            np.random.default_rng(50).standard_normal((192, 2)))
        t = q[:, 0].astype(np.float32)
        k = q[:, 1].astype(np.float32)
        self.ident._enrolled = {"Tony": t, "KK": k}
        self.ident._prints = {"Tony": [t], "KK": [k]}
        self.ident._metadata = {"Tony": {"samples": 1},
                                "KK": {"samples": 1}}
        emb = 0.7 * t + 0.8 * k  # own~0.66, other~0.75
        with patch.object(speaker_id, "AUTO_LEARN_FOREIGN_MIN", 0.90):
            self.assertFalse(self._learn(emb))
        self.assertEqual(len(self.ident._prints["Tony"]), 1)

    def test_refusal_streak_quarantines_and_fires_event(self):
        self._setup_profiles()
        t, k = _vec(70), _vec(71)
        emb = 0.75 * t + 0.65 * k
        emb /= np.linalg.norm(emb)
        for _ in range(speaker_id.QUARANTINE_REFUSALS):
            self.assertFalse(self._learn(emb))
        self.assertTrue(self.ident._metadata["Tony"]["quarantined"])
        self.assertEqual(len(self.events), 1)
        self.assertEqual(self.events[0]["name"], "Tony")
        self.assertEqual(
            self.events[0]["best_other_name"], "KK")
        # quarantined → early return before embedding; no more events
        with patch.object(self.ident, "_compute_embedding") as m:
            self.assertFalse(
                self.ident.auto_learn("Tony", b"\x00" * 1000))
        m.assert_not_called()
        self.assertEqual(len(self.events), 1)

    def test_success_resets_refusal_streak(self):
        self._setup_profiles()
        t, k = _vec(70), _vec(71)
        bad = 0.75 * t + 0.65 * k
        bad /= np.linalg.norm(bad)
        self.assertFalse(self._learn(bad))
        self.assertFalse(self._learn(bad))
        self.assertEqual(
            self.ident._metadata["Tony"]["learn_refusals"], 2)
        good = _vec(70) + 0.05 * _vec(72)
        good /= np.linalg.norm(good)
        self.assertTrue(self._learn(good))
        self.assertNotIn("learn_refusals", self.ident._metadata["Tony"])
        self.assertFalse(
            self.ident._metadata["Tony"].get("quarantined"))

    def test_set_quarantine_and_release(self):
        self._setup_profiles()
        self.assertTrue(self.ident.set_quarantine("tony"))
        self.assertTrue(self.ident._metadata["Tony"]["quarantined"])
        info = next(p for p in self.ident.enrolled_info()
                    if p["name"] == "Tony")
        self.assertTrue(info["quarantined"])
        self.ident._metadata["Tony"]["learn_refusals"] = 2
        self.assertTrue(
            self.ident.set_quarantine("Tony", quarantined=False))
        self.assertNotIn("quarantined", self.ident._metadata["Tony"])
        self.assertNotIn("learn_refusals", self.ident._metadata["Tony"])
        self.assertFalse(self.ident.set_quarantine("Nobody"))

    def test_force_enroll_clears_quarantine(self):
        self._setup_profiles()
        self.ident._metadata["Tony"]["quarantined"] = True
        self.ident._metadata["Tony"]["learn_refusals"] = 3
        with patch.object(self.ident, "_compute_embedding",
                          return_value=_vec(70)):
            self.ident.enroll("Tony", b"\x00" * 2000, force=True)
        self.assertNotIn("quarantined", self.ident._metadata["Tony"])
        self.assertNotIn("learn_refusals", self.ident._metadata["Tony"])

    def test_quarantine_flag_roundtrips(self):
        import json, tempfile
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "p.json")
            ident = speaker_id.SpeakerIdentifier()
            ident._profiles_path = speaker_id.Path(path)
            ident._enrolled = {"Tony": _vec(80)}
            ident._prints = {"Tony": [_vec(80)]}
            ident._metadata = {"Tony": {"quarantined": True,
                                        "learn_refusals": 3,
                                        "samples": 1}}
            ident._save_enrolled()
            data = json.loads(open(path).read())
            self.assertTrue(data["Tony"]["quarantined"])
            self.assertEqual(data["Tony"]["learn_refusals"], 3)
            fresh = speaker_id.SpeakerIdentifier()
            fresh._profiles_path = ident._profiles_path
            fresh._enrolled, fresh._prints, fresh._metadata = {}, {}, {}
            fresh._load_enrolled()
            self.assertTrue(fresh._metadata["Tony"]["quarantined"])
            self.assertEqual(
                fresh._metadata["Tony"]["learn_refusals"], 3)
            self.assertTrue(fresh.enrolled_info()[0]["quarantined"])


class SessionContestedAutoLearnTest(unittest.IsolatedAsyncioTestCase):
    """SESSION_CONTESTED contested events suspend auto_learn for the
    session (card speaker-auto-learn-quarantine leg 3): aborted pending
    switches and strong-but-rejected chunks are contested evidence."""

    async def _run(self, sequence):
        ident = speaker_id.SpeakerIdentifier()
        ident._enrolled, ident._prints, ident._metadata = {}, {}, {}
        patcher = patch.object(ident, "auto_learn")
        learn = patcher.start()
        self.addCleanup(patcher.stop)
        calls = []

        async def on_ident(name, conf):
            calls.append(name)

        sess = speaker_id.SpeakerSession(ident, on_ident)
        for row in sequence:
            name, conf = row[0], row[1]
            best_name = row[2] if len(row) > 2 else name
            best_score = row[3] if len(row) > 3 else conf
            with patch.object(ident, "identify_scored_ex",
                              return_value=(name, conf, best_name,
                                            best_score, None, 0.0)):
                await sess._identify(b"\x00" * 1000)
        return calls, sess, learn

    async def test_strong_rejected_misses_suspend_auto_learn(self):
        # Three chunks scoring over the identify bar yet naming nobody
        # (margin/media contest) trip the contested counter.
        calls, sess, learn = await self._run([
            ("Tony", 0.9), ("Tony", 0.9),       # establish Tony
            (None, 0.7, "Tony", 0.7),
            (None, 0.7, "Tony", 0.7),
            (None, 0.7, "Tony", 0.7),           # contested x3 → suspended
            ("Tony", 0.9), ("Tony", 0.9),       # stable hits — no learn
        ])
        self.assertTrue(sess._auto_learn_suspended)
        # only the switch-commit chunk learned before suspension
        self.assertEqual(learn.call_count, 1)

    async def test_switch_churn_suspends_auto_learn(self):
        calls, sess, learn = await self._run([
            ("Tony", 0.9), ("Tony", 0.9),       # establish Tony (learn x1)
            ("Kung", 0.6),                       # pending Kung=1
            ("Tony", 0.8),                       # abort → contested 1; learn
            ("Kung", 0.6),                       # pending Kung=1
            ("Michael", 0.6),                    # churn → contested 2
            ("Tony", 0.8),                       # abort → contested 3, susp.
            ("Tony", 0.9),                       # stable — no learn
        ])
        self.assertTrue(sess._auto_learn_suspended)
        self.assertEqual(learn.call_count, 2)

    async def test_weak_misses_are_not_contested(self):
        calls, sess, learn = await self._run([
            ("Tony", 0.9), ("Tony", 0.9),
            (None, 0.3, "Tony", 0.3),           # under threshold — no count
            (None, 0.3, "Tony", 0.3),
            (None, 0.3, "Tony", 0.3),
            ("Tony", 0.9),                      # still learns
        ])
        self.assertFalse(sess._auto_learn_suspended)
        self.assertEqual(sess._contested, 0)
        self.assertEqual(learn.call_count, 2)


class ShadowModeTest(unittest.TestCase):
    """ADA_SPEAKER_SHADOW_MODEL: the shadow backend scores every identify
    probe in parallel but never changes the primary decision."""

    class _FakeShadow:
        def __init__(self, emb):
            self._emb = emb

        def embed(self, wav):
            return self._emb

    def setUp(self):
        self.ident = speaker_id.SpeakerIdentifier()
        self.ident._enrolled = {}
        self.ident._prints = {}
        self.ident._metadata = {}
        self.ident._shadow = None
        self.ident._shadow_prints = {}
        self.ident._shadow_tried = True
        self.ident.on_shadow = None
        self.ident.shadow_stats = {"probes": 0, "agree": 0, "disagree": 0}
        self._pcm = b"\x00" * 64000
        self._patcher = patch.object(
            speaker_id, "SHADOW_MODEL", "fake-shadow.onnx")
        self._patcher.start()
        self.addCleanup(self._patcher.stop)

    def _run(self, primary_emb, shadow_emb):
        self.ident._shadow = self._FakeShadow(shadow_emb)
        events = []
        self.ident.on_shadow = events.append
        with patch.object(self.ident, "_compute_embedding",
                          return_value=primary_emb):
            name, score = self.ident.identify(self._pcm)
        return name, events

    def test_agree_logged_no_event_needed(self):
        tony = _vec(20)
        self.ident._enrolled = {"Tony": tony}
        self.ident._prints = {"Tony": [tony]}
        self.ident._shadow_prints = {"Tony": [_vec(50)]}
        name, events = self._run(tony, _vec(50))
        self.assertEqual(name, "Tony")
        self.assertEqual(len(events), 1)
        self.assertTrue(events[0]["agree"])
        self.assertEqual(events[0]["shadow_name"], "Tony")
        self.assertEqual(self.ident.shadow_stats["agree"], 1)

    def test_disagree_fires_event(self):
        tony, kk = _vec(20), _vec(21)
        self.ident._enrolled = {"Tony": tony, "KK": kk}
        self.ident._prints = {"Tony": [tony], "KK": [kk]}
        # shadow thinks the audio is KK, primary says Tony
        self.ident._shadow_prints = {"Tony": [_vec(60)], "KK": [_vec(50)]}
        name, events = self._run(tony, _vec(50))
        self.assertEqual(name, "Tony")          # primary wins — always
        self.assertEqual(len(events), 1)
        self.assertFalse(events[0]["agree"])
        self.assertEqual(events[0]["shadow_name"], "KK")
        self.assertEqual(self.ident.shadow_stats["disagree"], 1)

    def test_shadow_below_threshold_is_none(self):
        tony = _vec(20)
        self.ident._enrolled = {"Tony": tony}
        self.ident._prints = {"Tony": [tony]}
        # shadow emb far from its only print → shadow says None,
        # primary identified → disagree
        self.ident._shadow_prints = {"Tony": [_vec(50)]}
        name, events = self._run(tony, -_vec(50))
        self.assertEqual(name, "Tony")
        self.assertIsNone(events[0]["shadow_name"])

    def test_no_shadow_model_no_probe(self):
        with patch.object(speaker_id, "SHADOW_MODEL", ""):
            tony = _vec(20)
            self.ident._enrolled = {"Tony": tony}
            self.ident._prints = {"Tony": [tony]}
            with patch.object(self.ident, "_compute_embedding",
                              return_value=tony):
                name, _ = self.ident.identify(self._pcm)
            self.assertEqual(name, "Tony")
            self.assertEqual(self.ident.shadow_stats["probes"], 0)

    def test_shadow_failure_never_breaks_identify(self):
        tony = _vec(20)
        self.ident._enrolled = {"Tony": tony}
        self.ident._prints = {"Tony": [tony]}
        self.ident._shadow_prints = {"Tony": [_vec(50)]}

        class Boom:
            def embed(self, wav):
                raise RuntimeError("shadow crashed")
        self.ident._shadow = Boom()
        with patch.object(self.ident, "_compute_embedding",
                          return_value=tony):
            name, score = self.ident.identify(self._pcm)
        self.assertEqual(name, "Tony")
