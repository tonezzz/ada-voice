"""PWA manifest icon contract — card ada-voice-icon-chaba-phone.

Both manifest routes (/manifest.json and /i/<tok>/manifest.json) must ship
the Ada face icons generated into pwa/icons/ (scripts/pwa-icon-gen.py) so
Android Chrome offers a branded install instead of a generic shortcut.
Icon srcs stay relative so they resolve under reverse-proxy mount prefixes
(e.g. /apps/ha/ada-tony).
"""
import asyncio
import json
import os
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urljoin, urlparse

import pwa_server
from backend import auth

ROOT = Path(__file__).resolve().parents[1]
PWA = ROOT / "pwa"


def _png_size(path: Path) -> tuple[int, int]:
    head = path.read_bytes()[:24]
    if head[:8] != b"\x89PNG\r\n\x1a\n":
        raise AssertionError(f"{path} is not a PNG")
    return struct.unpack(">II", head[16:24])


def _icon_file(icon: dict, manifest_url: str) -> Path:
    """Resolve an icon src the way a browser does (against the manifest
    URL), then map the path onto pwa/ the way the "/" StaticFiles mount
    does after the proxy strips its mount prefix."""
    url = urljoin(manifest_url, icon["src"])
    path = urlparse(url).path
    for prefix in ("/apps/ha/ada-tony", ""):
        if prefix and path.startswith(prefix + "/"):
            path = path[len(prefix):]
            break
    return PWA / path.lstrip("/")


class PwaManifestIconTests(unittest.TestCase):
    def _check_icons(self, icons, manifest_url: str) -> None:
        self.assertEqual(len(icons), 4)
        self.assertEqual({i["purpose"] for i in icons}, {"any", "maskable"})
        any_sizes = set()
        for icon in icons:
            self.assertEqual(icon["type"], "image/png")
            self.assertFalse(icon["src"].startswith("/"),
                             "icon src must stay relative for proxy prefixes")
            f = _icon_file(icon, manifest_url)
            self.assertTrue(f.is_file(), f"{icon['src']} -> {f}")
            w, h = _png_size(f)
            ew, eh = (int(x) for x in icon["sizes"].split("x"))
            self.assertEqual((w, h), (ew, eh), icon["src"])
            self.assertEqual(w, h, "icons must be square")
            if icon["purpose"] == "any":
                any_sizes.add(icon["sizes"])
        # Chrome installability floor: 192px + 512px "any" icons.
        self.assertTrue({"192x192", "512x512"} <= any_sizes)

    def test_main_manifest_icons(self):
        m = asyncio.run(pwa_server.pwa_manifest())
        self._check_icons(m["icons"], "https://h/apps/ha/ada-tony/manifest.json")
        self._check_icons(m["icons"], "https://h/manifest.json")

    def test_static_manifest_file_matches(self):
        m = json.loads((PWA / "manifest.json").read_text())
        self._check_icons(m["icons"], "https://h/apps/ha/ada-tony/manifest.json")

    def test_invite_manifest_icons(self):
        f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        json.dump({}, f)
        f.close()
        self.addCleanup(os.unlink, f.name)
        env = {"ADA_KEYS_FILE": f.name, "ADA_INSTANCE_ID": "test"}
        with patch.dict(os.environ, env, clear=True):
            auth.create_key("user-kk", approved=False, person="KK",
                            invite=True)
            token = auth.invite_token_for("user-kk")
            self.assertTrue(token)
            m = asyncio.run(pwa_server.invite_manifest(token))
        self.assertEqual(m["name"], "ADA-HA-TEST(KK)")
        # The invite manifest sits at /i/<tok>/manifest.json — two segments
        # below the mount root — so its icon srcs climb back with "../../".
        for base in ("https://h/i/{t}/manifest.json",
                     "https://h/apps/ha/ada-tony/i/{t}/manifest.json"):
            self._check_icons(m["icons"], base.format(t=token))


if __name__ == "__main__":
    unittest.main()
