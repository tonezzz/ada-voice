"""honor-phone-native-app M3 (2026-12-22): the identity-gate backend.

- POST /api/speakers/match — base64 PCM16 clip -> identify_scored, same
  threshold/margin/media-pool decision as the live session path.
- SpeakerSession.assert_identity — the owner_assertion WS control stamps
  a fresh label so staleness checks treat the device-biometric gate like
  a live identification (a prior, not a lock).
"""
import base64
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import pwa_server
from backend.speaker_id import SpeakerSession


def _pcm(seconds: float = 3.0) -> bytes:
    return b"\x00\x00" * int(16000 * seconds)


class _Req:
    def __init__(self, body):
        self._body = body

    async def json(self):
        return self._body


class SpeakerMatchEndpointTests(unittest.IsolatedAsyncioTestCase):
    def _identifier(self, match="Tony", score=0.62):
        ident = MagicMock()
        ident.identify_scored.return_value = (match, score, "Tony", score)
        ident.score_audio.return_value = [
            {"name": "Tony", "score": score},
            {"name": "KK", "score": 0.31},
        ]
        ident.get_ha_person.return_value = "person.tony"
        ident.get_display_name.return_value = "Tony"
        ident.is_media.return_value = False
        return ident

    async def test_match_names_speaker(self):
        ident = self._identifier()
        with patch.object(pwa_server, "_require_api_key"), \
             patch.object(pwa_server, "SPEAKER_ID_ENABLED", True), \
             patch.object(pwa_server.SpeakerIdentifier, "get",
                          return_value=ident):
            req = _Req({"audio": base64.b64encode(_pcm()).decode()})
            out = await pwa_server.match_speaker(req)
        self.assertEqual(out["status"], "ok")
        self.assertEqual(out["match"], "Tony")
        self.assertEqual(out["score"], 0.62)
        self.assertEqual(out["ha_person"], "person.tony")
        self.assertEqual(out["threshold"], pwa_server.DEFAULT_THRESHOLD)
        ident.identify_scored.assert_called_once()

    async def test_match_miss_still_reports_best(self):
        ident = self._identifier(match=None, score=0.30)
        ident.identify_scored.return_value = (None, 0.30, "Tony", 0.30)
        with patch.object(pwa_server, "_require_api_key"), \
             patch.object(pwa_server, "SPEAKER_ID_ENABLED", True), \
             patch.object(pwa_server.SpeakerIdentifier, "get",
                          return_value=ident):
            req = _Req({"audio": base64.b64encode(_pcm()).decode()})
            out = await pwa_server.match_speaker(req)
        self.assertIsNone(out["match"])
        self.assertEqual(out["best"], "Tony")
        self.assertNotIn("ha_person", out)

    async def test_match_rejects_short_audio(self):
        ident = self._identifier()
        with patch.object(pwa_server, "_require_api_key"), \
             patch.object(pwa_server, "SPEAKER_ID_ENABLED", True), \
             patch.object(pwa_server.SpeakerIdentifier, "get",
                          return_value=ident):
            req = _Req({"audio": base64.b64encode(_pcm(0.5)).decode()})
            with self.assertRaises(Exception) as cm:
                await pwa_server.match_speaker(req)
        self.assertIn("too short", str(cm.exception))

    async def test_match_disabled_503(self):
        with patch.object(pwa_server, "_require_api_key"), \
             patch.object(pwa_server, "SPEAKER_ID_ENABLED", False):
            req = _Req({"audio": base64.b64encode(_pcm()).decode()})
            with self.assertRaises(Exception) as cm:
                await pwa_server.match_speaker(req)
        self.assertIn("disabled", str(cm.exception))


class AssertIdentityTests(unittest.TestCase):
    def test_assert_identity_stamps_fresh_label(self):
        ss = SpeakerSession(MagicMock(), AsyncMock())
        self.assertIsNone(ss.speaker_age_s())
        ss.assert_identity("Tony")
        self.assertEqual(ss.current_speaker, "Tony")
        age = ss.speaker_age_s()
        self.assertIsNotNone(age)
        self.assertLess(age, 5.0)


if __name__ == "__main__":
    unittest.main()
