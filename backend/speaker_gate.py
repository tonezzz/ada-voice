"""Speaker gate — pre-Gemini ambient-audio filter (card
ada-voice-speaker-gate-ambient-audio-bef-e5a1d0).

Problem: every client PCM frame was forwarded to provider.send_audio()
unconditionally, so TV / other people / ambient speech produced Gemini
VAD turns — phantom responses with real tool calls (market_quote,
plan_day, hotmail_mail observed 2026-12-25 on ada-ha :8006).

Design (option A — pre-gate): hold PCM in a short buffer while speaker
identity is unresolved; feed SpeakerSession verdicts via its on_chunk
hook and only forward audio Gemini should hear:

  HOLD   — buffering; resolves on a person hit (flush+pass), a media
           verdict (drop), or the hold deadline (pass — guest path).
  PASS   — forward everything; a media verdict drops to DROP.
  DROP   — swallow frames (keep a small resume tail); a person hit or
           a sustained run of non-media chunks restores PASS.

Guest/unenrolled speakers are never locked out: unresolved non-media
audio passes at the hold deadline and latches guest_ok for the session.
Media verdicts override every state — they are the only hard drop.

Modes (ADA_SPEAKER_GATE): off | shadow | enforce. Shadow runs the same
state machine but forwards every frame and only counts what it would
have done — the first-deploy soak mode.
"""

from __future__ import annotations

import logging
import os
import time
from typing import Any

logger = logging.getLogger("voice.speaker_gate")

# Bytes per second of pcm16 @16kHz mono — buffer sizing.
_BYTES_PER_S = 32000

MODE_OFF = "off"
MODE_SHADOW = "shadow"
MODE_ENFORCE = "enforce"


def gate_mode() -> str:
    mode = (os.environ.get("ADA_SPEAKER_GATE") or MODE_OFF).strip().lower()
    return mode if mode in (MODE_OFF, MODE_SHADOW, MODE_ENFORCE) else MODE_OFF


class SpeakerGate:
    """Per-session pre-provider audio gate driven by SpeakerSession
    chunk verdicts. feed() returns the pcm16 bytes to forward now —
    possibly empty, possibly a flushed hold buffer plus the frame."""

    def __init__(
        self,
        speaker_session: Any,
        identifier: Any,
        mode: str = MODE_ENFORCE,
    ) -> None:
        self._session = speaker_session
        self._identifier = identifier
        self.mode = mode
        # HOLD_MS must cover the first identification chunk (~2s of audio
        # + inference) or guests time out before any verdict exists.
        self.hold_s = float(os.environ.get("ADA_SPEAKER_GATE_HOLD_MS", "3000")) / 1000.0
        # Soft media bar: below the identify threshold a media profile can
        # still be the top scorer on ambient audio — counts as media
        # evidence only when it beats the best person score.
        self.media_soft = float(os.environ.get("ADA_SPEAKER_GATE_MEDIA_SOFT", "0.45"))
        # Consecutive soft-media chunks required to drop from PASS/HOLD —
        # one borderline chunk must never mute a room (the 2026-10-03
        # Tony-matched-media-profile incident).
        self.media_streak_need = int(os.environ.get("ADA_SPEAKER_GATE_MEDIA_STREAK", "2"))
        # Consecutive non-media chunks required to leave DROP when no
        # person hit arrives — unidentified audio gets the benefit of the
        # doubt (guest path) instead of staying muted forever.
        self.neutral_exit = int(os.environ.get("ADA_SPEAKER_GATE_NEUTRAL_EXIT", "3"))
        # Speaker label older than this re-arms HOLD for the next
        # utterance — a stale identity must not pass new audio blindly.
        self.stale_s = float(os.environ.get("ADA_SPEAKER_GATE_STALE_S", "30"))
        # Audio kept while dropping so a media→person transition doesn't
        # lose the start of the user's utterance.
        self.resume_s = float(os.environ.get("ADA_SPEAKER_GATE_RESUME_MS", "400")) / 1000.0

        self._state = "hold"          # hold | pass | drop
        self._buf = bytearray()       # held audio awaiting a verdict
        self._hold_started: float | None = None
        self._resume = bytearray()    # trailing audio kept during drop
        self._media_streak = 0
        self._neutral_streak = 0
        self._guest_ok = False        # unresolved-but-non-media latch
        self._last_transition = ""
        self._transition_at = time.monotonic()

        self.stats: dict[str, int] = {
            "frames_pass": 0, "frames_hold": 0, "frames_drop": 0,
            "bytes_pass": 0, "bytes_hold": 0, "bytes_drop": 0,
            "hold_flushes": 0, "media_drops": 0, "guest_timeouts": 0,
            "person_passes": 0, "resume_flushes": 0,
        }

    # -- verdict classification -------------------------------------

    def _verdict(self, ev: dict[str, Any]) -> str:
        """Map one identify_scored_ex chunk result to person|media_soft|
        neutral. `name` already encodes the hard media call (media profile
        won with margin); media_soft covers the ambiguous-but-media-top
        case the 4-tuple used to hide."""
        name = ev.get("name")
        if name is not None:
            return "media" if self._identifier.is_media(name) else "person"
        media_score = float(ev.get("media_score") or 0.0)
        best_score = float(ev.get("best_score") or 0.0)
        if (media_score >= self.media_soft and media_score > best_score):
            return "media_soft"
        return "neutral"

    def on_chunk(self, ev: dict[str, Any]) -> None:
        """SpeakerSession on_chunk hook — every completed ID chunk."""
        verdict = self._verdict(ev)
        self._apply_verdict(verdict, ev)

    def _apply_verdict(self, verdict: str, ev: dict[str, Any]) -> None:
        if verdict == "person":
            self.stats["person_passes"] += 1
            self._media_streak = 0
            self._neutral_streak = 0
            self._to_pass("person", ev)
        elif verdict == "media":
            self._media_streak = 0
            self._neutral_streak = 0
            self._to_drop("media", ev, immediate=True)
        elif verdict == "media_soft":
            self._media_streak += 1
            self._neutral_streak = 0
            if self._media_streak >= self.media_streak_need:
                self._to_drop("media_soft", ev, immediate=True)
        else:
            self._media_streak = 0
            self._neutral_streak += 1
            if self._state == "drop" and self._neutral_streak >= self.neutral_exit:
                self._to_pass("neutral_exit", ev)

    # -- state transitions ------------------------------------------

    def _transition(self, new: str, why: str) -> None:
        if new == self._state:
            return
        prev = self._state
        self._state = new
        self._last_transition = why
        self._transition_at = time.monotonic()
        self.stats[f"to_{new}"] = self.stats.get(f"to_{new}", 0) + 1
        logger.info(
            "speaker-gate %s -> %s (%s)", prev, new, why)

    def _to_pass(self, why: str, ev: dict[str, Any] | None = None) -> None:
        # Flush held audio (or the drop resume tail) so the provider sees
        # the voice that earned the pass. stashed bytes are picked up by
        # the next feed() — on_chunk runs outside the audio loop.
        pending = bytearray(getattr(self, "_pending", b""))
        if self._state == "hold" and self._buf:
            pending += self._buf
            self.stats["hold_flushes"] += 1
            self.stats["bytes_pass"] += len(self._buf)
            self._buf.clear()
        elif self._state == "drop" and self._resume:
            pending += self._resume
            self.stats["resume_flushes"] += 1
            self.stats["bytes_pass"] += len(self._resume)
            self._resume.clear()
        self._pending = bytes(pending)
        self._hold_started = None
        self._transition("pass", why)

    def _to_drop(self, why: str, ev: dict[str, Any], immediate: bool) -> None:
        if self._state == "drop":
            return
        self.stats["media_drops"] += 1
        if self._state == "hold":
            # Held audio was never vetted — discard it; the media verdict
            # covers the whole window that produced it.
            self.stats["bytes_drop"] += len(self._buf)
            self._buf.clear()
        self._resume = bytearray(self._resume[-int(self.resume_s * _BYTES_PER_S):])
        self._hold_started = None
        self._transition("drop", why)

    # -- frame path ---------------------------------------------------

    def _take_pending(self) -> bytes:
        pending = getattr(self, "_pending", b"")
        self._pending = b""
        return pending

    def _established_speaker_ok(self) -> bool:
        """Fresh non-media identification — pass without holding."""
        try:
            name = self._session.current_speaker
            if not name or self._identifier.is_media(name):
                return False
            age = self._session.speaker_age_s()
            return age is not None and age < self.stale_s
        except Exception:
            return False

    def _media_speaker_active(self) -> bool:
        try:
            name = self._session.current_speaker
            if not name or not self._identifier.is_media(name):
                return False
            age = self._session.speaker_age_s()
            return age is None or age < self.stale_s
        except Exception:
            return False

    def feed(self, pcm16: bytes) -> bytes:
        """Consume one client frame; return pcm16 bytes to forward to the
        provider now (b"" = hold/drop). Shadow mode forwards everything
        and only counts the hypothetical decision."""
        now = time.monotonic()
        out = bytearray(self._take_pending())

        # A fresh media label drops immediately — no need to wait for the
        # next chunk verdict while the TV is still playing.
        if self._state != "drop" and self._media_speaker_active():
            self._to_drop("media_label", None, immediate=True)
        # A stale non-media label re-arms the hold for the next utterance.
        elif self._state == "pass":
            try:
                name = self._session.current_speaker
                age = self._session.speaker_age_s()
                if (name is not None and age is not None
                        and age >= self.stale_s
                        and not self._identifier.is_media(name)):
                    self._guest_ok = False
                    self._transition("hold", "speaker_stale")
                    self._hold_started = now
                    self._buf = bytearray()
            except Exception:
                pass

        if self._state == "drop":
            self.stats["frames_drop"] += 1
            self.stats["bytes_drop"] += len(pcm16)
            tail = int(self.resume_s * _BYTES_PER_S)
            self._resume.extend(pcm16)
            if len(self._resume) > tail:
                del self._resume[: len(self._resume) - tail]
            decision = "drop"
        elif self._state == "pass" or self._guest_ok or self._established_speaker_ok():
            if self._state == "hold" and self._buf:
                # Fast-path pass (established speaker / guest latch) —
                # the held audio earned the pass too.
                out.extend(self._buf)
                self.stats["hold_flushes"] += 1
                self.stats["bytes_pass"] += len(self._buf)
                self._buf.clear()
            if self._state != "pass":
                self._transition("pass", "fast_path")
                self._hold_started = None
            self.stats["frames_pass"] += 1
            self.stats["bytes_pass"] += len(pcm16)
            out.extend(pcm16)
            decision = "pass"
        else:
            # HOLD — buffer until a verdict or the deadline.
            if self._hold_started is None:
                self._hold_started = now
            self._buf.extend(pcm16)
            cap = int(self.hold_s * _BYTES_PER_S) + _BYTES_PER_S
            if len(self._buf) > cap or now - self._hold_started >= self.hold_s:
                self.stats["guest_timeouts"] += 1
                self._guest_ok = True
                out.extend(self._buf)
                self.stats["bytes_pass"] += len(self._buf)
                self.stats["frames_hold"] += 1
                self._buf.clear()
                self._hold_started = None
                self._transition("pass", "hold_timeout")
                decision = "timeout_pass"
            else:
                self.stats["frames_hold"] += 1
                self.stats["bytes_hold"] += len(pcm16)
                decision = "hold"

        if self.mode == MODE_SHADOW:
            # Shadow: every frame already streams live — count the
            # hypothetical and return only the current frame (pending
            # flush bytes were streamed when they arrived).
            self._shadow_log(decision)
            return pcm16
        return bytes(out)

    def _shadow_log(self, decision: str) -> None:
        # Rate-limit: log transitions and drops, not every held frame.
        if decision in ("drop", "timeout_pass") or \
                getattr(self, "_shadow_last", None) != decision:
            logger.info(
                "speaker-gate shadow decision=%s state=%s streaks(m=%d,n=%d)",
                decision, self._state, self._media_streak, self._neutral_streak)
            self._shadow_last = decision

    def stats_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "state": self._state,
            "transition": self._last_transition,
            "guest_ok": self._guest_ok,
            "media_streak": self._media_streak,
            "neutral_streak": self._neutral_streak,
            "hold_s": self.hold_s,
            **self.stats,
        }
