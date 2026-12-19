"""Mention-gate for TG_GROUP_MENTION_ONLY_CHATS — a gated group chat
only reaches Ada when the message targets the bot."""

from __future__ import annotations

import importlib
import os
import sys
import types
import unittest
from unittest.mock import patch

for _module in ("httpx", "websockets"):
    try:
        importlib.import_module(_module)
    except ModuleNotFoundError:
        sys.modules[_module] = types.ModuleType(_module)

os.environ.setdefault("TELEGRAM_BOT_TOKEN", "test-token")
os.environ.setdefault("ADA_API_KEY", "test-key")

from backend import tg_relay


def _relay(username="ChabaBot", bot_id=777):
    r = tg_relay.TgRelay.__new__(tg_relay.TgRelay)
    r.bot_username = username
    r.bot_id = bot_id
    return r


def _msg(text="", entities=None, caption=None, caption_entities=None,
         reply_from=None):
    m = {"message_id": 1, "text": text,
         "entities": entities or [],
         "caption": caption,
         "caption_entities": caption_entities or []}
    if reply_from is not None:
        m["reply_to_message"] = {"from": reply_from}
    return m


class MentionGateTests(unittest.TestCase):
    def setUp(self):
        self.relay = _relay()
        # deterministic trigger: persona default would be 'ada' here
        self.env = patch.dict(os.environ, {"TG_GROUP_TRIGGER": "chaba"})
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_trigger_prefix_addresses(self):
        self.assertTrue(self.relay._addressed(_msg("chaba gold status?"),
                                              "chaba gold status?"))
        self.assertTrue(self.relay._addressed(_msg("Chaba"), "Chaba"))

    def test_trigger_requires_word_boundary(self):
        self.assertFalse(self.relay._addressed(_msg("chabot gold?"),
                                               "chabot gold?"))
        self.assertFalse(self.relay._addressed(_msg("gold status?"),
                                               "gold status?"))

    def test_mention_entity_addresses(self):
        # "@ChabaBot hi" — mention entity offset 0 len 9
        m = _msg("@ChabaBot hi", entities=[
            {"type": "mention", "offset": 0, "length": 9}])
        self.assertTrue(self.relay._addressed(m, "@ChabaBot hi"))

    def test_mention_entity_wrong_bot_ignored(self):
        m = _msg("@OtherBot hi", entities=[
            {"type": "mention", "offset": 0, "length": 9}])
        self.assertFalse(self.relay._addressed(m, "@OtherBot hi"))

    def test_text_mention_by_user_id(self):
        m = _msg("hey", entities=[
            {"type": "text_mention", "offset": 0, "length": 3,
             "user": {"id": 777, "username": "chababot"}}])
        self.assertTrue(self.relay._addressed(m, "hey"))

    def test_reply_to_bot_addresses(self):
        m = _msg("and what about silver?",
                 reply_from={"id": 777, "is_bot": True})
        self.assertTrue(self.relay._addressed(m, "and what about silver?"))

    def test_reply_to_human_ignored(self):
        m = _msg("me too", reply_from={"id": 12345, "is_bot": False})
        self.assertFalse(self.relay._addressed(m, "me too"))

    def test_caption_mention_addresses_photo(self):
        m = _msg(caption="@ChabaBot what is this?", caption_entities=[
            {"type": "mention", "offset": 0, "length": 9}])
        self.assertTrue(self.relay._addressed(m, ""))

    def test_utf16_offsets_with_thai_prefix(self):
        # Thai chars are BMP (1 UTF-16 unit each) but emoji are 2 —
        # entity offsets count UTF-16 units, not code points.
        text = "👍 @ChabaBot gold?"
        # "👍 " = 3 UTF-16 units (surrogate pair + space)
        m = _msg(text, entities=[
            {"type": "mention", "offset": 3, "length": 9}])
        self.assertTrue(self.relay._addressed(m, text))

    def test_plain_message_not_addressed(self):
        self.assertFalse(self.relay._addressed(
            _msg("explain OPS-123"), "explain OPS-123"))


class GateChatsParsingTests(unittest.TestCase):
    def test_parses_chat_ids(self):
        with patch.dict(os.environ,
                        {"TG_GROUP_MENTION_ONLY_CHATS": "-1003998821809, -42"}):
            self.assertEqual(tg_relay._mention_gate_chats(),
                             {-1003998821809, -42})
        with patch.dict(os.environ, {"TG_GROUP_MENTION_ONLY_CHATS": ""}):
            self.assertEqual(tg_relay._mention_gate_chats(), set())


if __name__ == "__main__":
    unittest.main()
