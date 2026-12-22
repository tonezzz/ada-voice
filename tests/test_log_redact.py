import hashlib
import logging
import unittest

from backend import log_redact


def _dev_hash(value):
    return "dev-" + hashlib.sha256(value.encode()).hexdigest()[:12]


class RedactRequestTargetTests(unittest.TestCase):
    def test_ws_handshake_query(self):
        out = log_redact.redact_request_target(
            "/ws?device_id=termux-spike&api_key=ada-secret123&channel=web")
        self.assertIn(f"device_id={_dev_hash('termux-spike')}", out)
        self.assertIn("channel=web", out)
        self.assertIn("api_key=<redacted>", out)
        self.assertNotIn("ada-secret123", out)
        self.assertNotIn("termux-spike", out)

    def test_http_access_path_query(self):
        out = log_redact.redact_request_target(
            "/api/auth/status?api_key=ada-x&device_id=d1")
        self.assertIn("api_key=<redacted>", out)
        self.assertIn(f"device_id={_dev_hash('d1')}", out)
        self.assertNotIn("ada-x", out)
        self.assertNotIn("device_id=d1", out)

    def test_device_id_hash_deterministic_and_distinct(self):
        a = log_redact.redact_request_target("/ws?device_id=dev-a&channel=web")
        b = log_redact.redact_request_target("/ws?device_id=dev-a&channel=web")
        c = log_redact.redact_request_target("/ws?device_id=dev-b&channel=web")
        self.assertEqual(a, b)                      # same device correlates
        self.assertNotEqual(a, c)                   # different device differs
        self.assertIn(_dev_hash("dev-a"), a)
        self.assertIn(_dev_hash("dev-b"), c)
        # device_id mid-query and repeated params both hash.
        out = log_redact.redact_request_target(
            "/ws?channel=web&device_id=x1&device_id=x2")
        self.assertIn(f"device_id={_dev_hash('x1')}", out)
        self.assertIn(f"device_id={_dev_hash('x2')}", out)
        self.assertNotIn("x1", out.replace(_dev_hash("x1"), ""))
        self.assertNotIn("x2", out.replace(_dev_hash("x2"), ""))

    def test_secret_query_names(self):
        for name in ("api_key", "token", "key", "secret", "password",
                     "access_token", "session", "invite"):
            out = log_redact.redact_request_target(f"/x?{name}=s3cr3t&ok=1")
            self.assertIn(f"{name}=<redacted>", out, name)
            self.assertIn("ok=1", out, name)
            self.assertNotIn("s3cr3t", out, name)

    def test_token_paths(self):
        for target in ("/i/tok123", "/i/tok123/manifest.json",
                       "/redeem/tok123", "/api/invite/tok123",
                       "/api/invite/tok123/redeem",
                       "/api/chaba/ha-bridge/tok123",
                       "/apps/ha/ada-tony/i/tok123"):
            out = log_redact.redact_request_target(target)
            self.assertNotIn("tok123", out, target)
            self.assertIn("<redacted>", out, target)

    def test_benign_targets_untouched(self):
        for target in (
            "/api/health",
            "/ws?channel=web&mode=text&chat_id=c1",
            "/api/auth/invites/user-kk",
            "/api/auth/keys/user-kk/redeem",
            "/api/auth/redeem-token",
            "/api/documents/spec/guide/pdf",
        ):
            self.assertEqual(
                log_redact.redact_request_target(target), target, target)

    def test_non_string_passthrough(self):
        self.assertIsNone(log_redact.redact_request_target(None))
        self.assertEqual(log_redact.redact_request_target(200), 200)


class SecretScrubFilterTests(unittest.TestCase):
    def _record(self, msg, args):
        return logging.LogRecord("uvicorn.error", logging.INFO, __file__,
                                 1, msg, args, None)

    def test_ws_accepted_args_scrubbed(self):
        rec = self._record(
            '%s - "WebSocket %s" [accepted]',
            ("1.2.3.4:5678", "/ws?device_id=d&api_key=ada-x"))
        self.assertTrue(log_redact.SecretScrubFilter().filter(rec))
        self.assertEqual(rec.args[0], "1.2.3.4:5678")
        self.assertIn("api_key=<redacted>", rec.args[1])
        self.assertIn(f"device_id={_dev_hash('d')}", rec.args[1])
        self.assertNotIn("ada-x", rec.args[1])
        self.assertNotIn("device_id=d&", rec.args[1])

    def test_access_log_args_scrubbed(self):
        rec = self._record(
            '%s - "%s %s HTTP/%s" %d',
            ("1.2.3.4:5678", "GET",
             "/i/tok99?x=1", "1.1", 200))
        log_redact.SecretScrubFilter().filter(rec)
        self.assertIn("/i/<redacted>", rec.args[2])
        self.assertNotIn("tok99", rec.args[2])

    def test_install_attaches_and_is_idempotent(self):
        log_redact.install()
        log_redact.install()
        for name in ("uvicorn.access", "uvicorn.error"):
            logger = logging.getLogger(name)
            self.assertTrue(
                any(isinstance(f, log_redact.SecretScrubFilter)
                    for f in logger.filters), name)


if __name__ == "__main__":
    unittest.main()
