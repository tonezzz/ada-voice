import logging
import unittest

from backend import log_redact


class SanitizeRequestTargetTests(unittest.TestCase):
    def test_ws_api_key_query_redacted(self):
        self.assertEqual(
            log_redact.sanitize_request_target(
                "/ws?device_id=termux-spike&api_key=ada-SECRET&mode=text"),
            "/ws?device_id=termux-spike&api_key=<redacted>&mode=text")

    def test_redeem_landing_key_redacted(self):
        # /redeem/<tok> 302s to /?api_key=<raw key> — that GET is the
        # scariest access-log leak (full key, not a session).
        self.assertEqual(
            log_redact.sanitize_request_target("/?api_key=ada-SECRET"),
            "/?api_key=<redacted>")

    def test_secret_path_tokens_redacted(self):
        for path in ("/i/TOK123", "/i/TOK123/manifest.json",
                     "/redeem/TOK123", "/api/invite/TOK123",
                     "/api/invite/TOK123/redeem",
                     "/api/chaba/ha-bridge/TOK123"):
            out = log_redact.sanitize_request_target(path + "?device_id=d")
            self.assertNotIn("TOK123", out, path)
            self.assertIn("<redacted>", out, path)

    def test_secret_path_under_proxy_prefix(self):
        out = log_redact.sanitize_request_target(
            "/apps/ha/ada-tony/i/TOK123?x=1")
        self.assertEqual(out, "/apps/ha/ada-tony/i/<redacted>?x=1")

    def test_benign_params_and_paths_untouched(self):
        for target in ("/ws?device_id=d&channel=line&chat_id=42&mode=text",
                       "/api/health",
                       "/api/chat/history?since=2026-01-01",
                       "/ws?monkey=business&keyboard=cat"):
            self.assertEqual(log_redact.sanitize_request_target(target),
                             target)

    def test_various_secret_param_names(self):
        for name in ("api_key", "Api_Key", "token", "key", "secret",
                     "session", "access_token"):
            out = log_redact.sanitize_request_target(f"/x?{name}=s3cr3t&ok=1")
            self.assertNotIn("s3cr3t", out, name)
            self.assertIn("ok=1", out, name)


def _record(logger_name, msg, args):
    return logging.LogRecord(logger_name, logging.INFO, __file__, 1,
                             msg, args, None)


class AccessLogFilterTests(unittest.TestCase):
    def test_rewrites_path_query_arg(self):
        rec = _record("uvicorn.access",
                      '%s - "%s %s HTTP/%s" %d',
                      ("1.2.3.4:5", "GET", "/?api_key=ada-SECRET", "1.1", 200))
        self.assertTrue(log_redact._AccessLogFilter().filter(rec))
        self.assertEqual(rec.args[2], "/?api_key=<redacted>")
        self.assertEqual(rec.args[4], 200)

    def test_ignores_non_tuple_args(self):
        rec = _record("uvicorn.access", "plain message", None)
        self.assertTrue(log_redact._AccessLogFilter().filter(rec))
        self.assertIsNone(rec.args)


class WsHandshakeFilterTests(unittest.TestCase):
    def test_accepted_line_sanitized(self):
        rec = _record("uvicorn.error",
                      '%s - "WebSocket %s" [accepted]',
                      ("1.2.3.4:5", "/ws?device_id=d&api_key=ada-SECRET"))
        self.assertTrue(log_redact._WsHandshakeFilter().filter(rec))
        self.assertEqual(rec.args[1],
                         "/ws?device_id=d&api_key=<redacted>")

    def test_status_line_keeps_status_arg(self):
        rec = _record("uvicorn.error",
                      '%s - "WebSocket %s" %d',
                      ("1.2.3.4:5", "/ws?api_key=ada-SECRET", 403))
        self.assertTrue(log_redact._WsHandshakeFilter().filter(rec))
        self.assertEqual(rec.args[1], "/ws?api_key=<redacted>")
        self.assertEqual(rec.args[2], 403)

    def test_other_uvicorn_error_records_untouched(self):
        rec = _record("uvicorn.error",
                      "Exception in ASGI application\n",
                      ("traceback-ish",))
        self.assertTrue(log_redact._WsHandshakeFilter().filter(rec))
        self.assertEqual(rec.args, ("traceback-ish",))


class InstallTests(unittest.TestCase):
    def test_install_attaches_filters_once(self):
        log_redact.install()
        log_redact.install()  # idempotent
        access = logging.getLogger("uvicorn.access")
        error = logging.getLogger("uvicorn.error")
        self.assertEqual(
            sum(isinstance(f, log_redact._AccessLogFilter)
                for f in access.filters), 1)
        self.assertEqual(
            sum(isinstance(f, log_redact._WsHandshakeFilter)
                for f in error.filters), 1)


if __name__ == "__main__":
    unittest.main()
