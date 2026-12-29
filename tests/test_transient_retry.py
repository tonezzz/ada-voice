"""Transient connection-retry + drive data-size windowing
(card fix-data-size-and-connection-errors-caus-6c9d3c).

Covers the two reported failure classes:
- connection errors: one refused/reset/timed-out call used to fail the
  whole tool call and trip the session storm breaker — the doc-archive
  REST helpers, the vcast relay helper, and the HA actuation/state
  calls now retry bounded transport failures.
- data size: drive get on a long text file dead-ended on the result
  cap ('result too large — ask for a specific section' with no way to
  ask for one). offset/max_chars now page the text, and files the
  service marks too_large are fetched via the minted media endpoint.
"""
import io
import json
import os
import unittest
import urllib.error
import urllib.request
from unittest.mock import AsyncMock, patch

os.environ.setdefault("ADA_MEMORY_BANKS_FILE", "/nonexistent-banks.json")

import httpx  # noqa: E402

from backend import doc_archive_client  # noqa: E402
from backend.home_assistant import HomeAssistantClient  # noqa: E402


class _FakeHTTP:
    """Minimal urlopen response: context manager + .read()."""

    def __init__(self, body: bytes):
        self._body = body

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _http_error(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        "http://x/", code, "err", {}, io.BytesIO(b"{}"))


class DocArchiveRetryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self._backoff = doc_archive_client._RETRY_BACKOFF_S
        doc_archive_client._RETRY_BACKOFF_S = (0.0, 0.0)

    async def asyncTearDown(self):
        doc_archive_client._RETRY_BACKOFF_S = self._backoff

    async def test_get_retries_transient_urlerror_then_succeeds(self):
        calls = []

        def fake_urlopen(req, timeout=0):
            calls.append(req.full_url)
            if len(calls) < 3:
                raise urllib.error.URLError("connection refused")
            return _FakeHTTP(b'{"ok": true}')

        with patch("urllib.request.urlopen", side_effect=fake_urlopen):
            out = await doc_archive_client.doc_get("slug1")
        self.assertEqual(out, {"ok": True})
        self.assertEqual(len(calls), 3)

    async def test_get_gives_up_after_max_attempts(self):
        with patch("urllib.request.urlopen",
                   side_effect=urllib.error.URLError("refused")) as m:
            with self.assertRaises(urllib.error.URLError):
                await doc_archive_client.doc_get("slug1")
        self.assertEqual(m.call_count, doc_archive_client._RETRY_ATTEMPTS)

    async def test_http_404_is_not_retried(self):
        with patch("urllib.request.urlopen",
                   side_effect=_http_error(404)) as m:
            with self.assertRaises(urllib.error.HTTPError):
                await doc_archive_client._get("http://x/y")
        self.assertEqual(m.call_count, 1)

    async def test_http_502_is_retried(self):
        seq = [_http_error(502), _FakeHTTP(b"[]")]
        def pop(req, timeout=0):
            item = seq.pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        with patch("urllib.request.urlopen",
                   side_effect=pop) as m:
            out = await doc_archive_client.doc_search("q")
        self.assertEqual(out, [])
        self.assertEqual(m.call_count, 2)

    async def test_drive_get_survives_transient_then_returns(self):
        payload = json.dumps({"id": "f1", "text": "hello"}).encode()
        seq = [urllib.error.URLError("reset"), _FakeHTTP(payload)]
        def pop(req, timeout=0):
            item = seq.pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        with patch("urllib.request.urlopen", side_effect=pop):
            out = await doc_archive_client.drive_get("f1")
        self.assertEqual(out["text"], "hello")


class DriveGetWindowTests(unittest.IsolatedAsyncioTestCase):
    async def test_text_is_windowed_with_paging_markers(self):
        body = "x" * 5000
        payload = json.dumps({"id": "f1", "text": body}).encode()
        with patch("urllib.request.urlopen",
                   return_value=_FakeHTTP(payload)):
            out = await doc_archive_client.drive_get(
                "f1", offset=100, max_chars=50)
        self.assertEqual(out["text"], "x" * 50)
        self.assertEqual(out["text_total_chars"], 5000)
        self.assertEqual(out["text_offset"], 100)
        self.assertTrue(out["text_truncated"])

    async def test_unwindowed_get_still_reports_total(self):
        payload = json.dumps({"id": "f1", "text": "short"}).encode()
        with patch("urllib.request.urlopen",
                   return_value=_FakeHTTP(payload)):
            out = await doc_archive_client.drive_get("f1")
        self.assertEqual(out["text"], "short")
        self.assertEqual(out["text_total_chars"], 5)
        self.assertFalse(out["text_truncated"])

    async def test_too_large_file_pages_via_media_endpoint(self):
        # Service marks oversized text too_large with no inline text —
        # the client mints a media token and windows the fetched bytes.
        big = ("line of text\n" * 40000)  # ~440KB, over any sane window
        file_resp = json.dumps(
            {"id": "f1", "mimeType": "text/plain", "too_large": True,
             "media_url": "/v1/drive/media/f1?t=tok"}).encode()
        token_resp = json.dumps({"url": "/v1/drive/media/f1?t=tok"}).encode()
        seen = []

        def fake_urlopen(req, timeout=0):
            url = req.full_url
            seen.append(url)
            if url.endswith("/v1/drive/file/f1"):
                return _FakeHTTP(file_resp)
            if url.endswith("/v1/drive/media-token"):
                return _FakeHTTP(token_resp)
            if "/v1/drive/media/f1" in url:
                return _FakeHTTP(big.encode())
            raise AssertionError(f"unexpected url {url}")

        with patch("urllib.request.urlopen", side_effect=fake_urlopen):
            out = await doc_archive_client.drive_get(
                "f1", offset=12, max_chars=20)
        self.assertNotIn("too_large", out)
        self.assertEqual(out["text"], big[12:32])
        self.assertEqual(out["text_total_chars"], len(big))
        self.assertTrue(out["text_truncated"])
        # media-token + media fetch both happened
        self.assertTrue(any(u.endswith("/v1/drive/media-token")
                            for u in seen))

    async def test_too_large_without_window_stays_metadata_only(self):
        file_resp = json.dumps(
            {"id": "f1", "mimeType": "text/plain", "too_large": True,
             "media_url": "/v1/drive/media/f1?t=tok"}).encode()
        with patch("urllib.request.urlopen",
                   return_value=_FakeHTTP(file_resp)) as m:
            out = await doc_archive_client.drive_get("f1")
        self.assertTrue(out["too_large"])
        self.assertEqual(m.call_count, 1)  # no media fetch without a window


class _FakeHAResponse:
    def __init__(self, payload):
        self.payload = payload
        self.status_code = 200

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


class HomeAssistantRetryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        os.environ["HOME_ASSISTANT_TOKEN"] = "test-token"
        self._backoff = __import__(
            "backend.home_assistant", fromlist=["x"])._RETRY_BACKOFF_S
        import backend.home_assistant as ha
        ha._RETRY_BACKOFF_S = (0.0, 0.0)

    async def asyncTearDown(self):
        import backend.home_assistant as ha
        ha._RETRY_BACKOFF_S = self._backoff
        os.environ.pop("HOME_ASSISTANT_TOKEN", None)

    async def test_media_player_retries_transient_connect_error(self):
        client = AsyncMock()
        client.post.side_effect = [
            httpx.ConnectError("refused"),
            _FakeHAResponse([]),
        ]
        home = HomeAssistantClient(client=client)
        out = await home.control_media_player(
            "media_player.tony_tv_cast", "media_play")
        self.assertEqual(out["action"], "media_play")
        self.assertEqual(client.post.await_count, 2)

    async def test_set_power_retries_then_raises_after_max(self):
        client = AsyncMock()
        client.post.side_effect = httpx.ConnectError("refused")
        home = HomeAssistantClient(client=client)
        with self.assertRaises(httpx.ConnectError):
            await home.set_power("light.office", True)
        import backend.home_assistant as ha
        self.assertEqual(client.post.await_count, ha._RETRY_ATTEMPTS)

    async def test_get_state_retries_transient_read_timeout(self):
        client = AsyncMock()
        client.get.side_effect = [
            httpx.ReadTimeout("slow"),
            _FakeHAResponse({"entity_id": "light.office", "state": "on"}),
        ]
        home = HomeAssistantClient(client=client)
        st = await home.get_state("light.office")
        self.assertEqual(st["state"], "on")
        self.assertEqual(client.get.await_count, 2)

    async def test_http_status_error_is_not_retried(self):
        request = httpx.Request("POST", "http://ha/api/services/x")
        response = httpx.Response(500, request=request)
        resp = _FakeHAResponse({})
        resp.raise_for_status = lambda: response.raise_for_status()
        client = AsyncMock()
        client.post.return_value = resp
        home = HomeAssistantClient(client=client)
        with self.assertRaises(httpx.HTTPStatusError):
            await home.set_power("light.office", True)
        self.assertEqual(client.post.await_count, 1)


if __name__ == "__main__":
    unittest.main()
