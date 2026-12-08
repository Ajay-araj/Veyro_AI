"""Live dictation relay: browser <-> /voice/dictate <-> (fake) Sarvam socket."""

from __future__ import annotations

import asyncio
import base64
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.routers import voice  # noqa: E402


class FakeSarvam:
    """Echoes a partial for each audio frame, and finals after "end"."""

    def __init__(self):
        self.sent = []
        self.queue: asyncio.Queue = asyncio.Queue()
        self.closed = False

    async def send(self, raw):
        msg = json.loads(raw)
        self.sent.append(msg)
        if msg["event"] == "audio_input":
            n = len([m for m in self.sent if m["event"] == "audio_input"])
            await self.queue.put({"event": "vad.speech_start"})
            await self.queue.put({
                "event": "transcript.partial", "utterance_idx": 0,
                "text": "नमस्ते" * n, "language_code": "hi",
            })
        elif msg["event"] == "end":
            await self.queue.put({
                "event": "transcript.final", "utterance_idx": 0,
                "text": "नमस्ते", "language_code": "hi-IN",
            })
            await self.queue.put({"event": "dictation.final", "utterance_idx": 0, "text": "नमस्ते।"})
            await self.queue.put({"event": "session.end"})

    def __aiter__(self):
        return self

    async def __anext__(self):
        item = await self.queue.get()
        return json.dumps(item)

    async def close(self):
        self.closed = True


def _app():
    app = FastAPI()
    app.include_router(voice.dictate_router)
    return app


class TestDictateRelay(unittest.TestCase):
    def test_relays_audio_and_streams_transcripts(self):
        fake = FakeSarvam()

        async def connect():
            return fake

        with patch.object(voice, "_connect_upstream", connect), \
                patch.object(voice.sarvam, "is_configured", return_value=True), \
                TestClient(_app()) as client, \
                client.websocket_connect("/voice/dictate") as ws:
            ws.send_json({"token": None})
            ws.send_bytes(b"\x01\x00" * 1600)
            partial = ws.receive_json()
            self.assertEqual(partial["event"], "transcript.partial")
            self.assertEqual(partial["language_code"], "hi-IN")
            ws.send_text(json.dumps({"event": "end"}))
            events = [ws.receive_json() for _ in range(3)]

        self.assertEqual([e["event"] for e in events],
                         ["transcript.final", "dictation.final", "session.end"])
        self.assertEqual(events[1]["text"], "नमस्ते।")
        audio = [m for m in fake.sent if m["event"] == "audio_input"]
        self.assertEqual(base64.b64decode(audio[0]["audio"]), b"\x01\x00" * 1600)
        self.assertEqual(fake.sent[-1], {"event": "end"})
        self.assertTrue(fake.closed)

    def test_romanized_sentences_come_back_in_their_own_script(self):
        script = [
            {"event": "transcript.partial", "utterance_idx": 0, "text": "Enikku", "language_code": "en-IN"},
            {"event": "dictation.final", "utterance_idx": 0, "text": "Enikku joli venam.", "language_code": "en-IN"},
            {"event": "transcript.partial", "utterance_idx": 1, "text": "Kochiyil", "language_code": "en-IN"},
            {"event": "error", "message": "minor", "is_fatal": False},
            {"event": "dictation.final", "utterance_idx": 1, "text": "Find me jobs.", "language_code": "en-IN"},
            {"event": "session.end"},
        ]

        class Scripted(FakeSarvam):
            async def send(self, raw):
                self.sent.append(json.loads(raw))
                if self.sent[-1]["event"] == "end":
                    for item in script:
                        await self.queue.put(item)
                        await asyncio.sleep(0.05)  # speech takes time

        fake = Scripted()

        async def connect():
            return fake

        native = {"Enikku joli venam.": "എനിക്ക് ജോലി വേണം.", "Kochiyil": "കൊച്ചിയിൽ"}
        langs = {"Enikku joli venam.": "ml-IN", "Find me jobs.": "en-IN"}
        with patch.object(voice, "_connect_upstream", connect), \
                patch.object(voice.sarvam, "is_configured", return_value=True), \
                patch.object(voice.sarvam, "detect_language", side_effect=langs.get), \
                patch.object(voice.sarvam, "transliterate",
                             side_effect=lambda text, lang: native[text]) as translit, \
                TestClient(_app()) as client, \
                client.websocket_connect("/voice/dictate") as ws:
            ws.send_json({"token": None})
            ws.send_text(json.dumps({"event": "end"}))
            events = []
            while not events or events[-1]["event"] != "session.end":
                events.append(ws.receive_json())

        texts = [(e["event"], e.get("text"), e.get("language_code")) for e in events]
        self.assertEqual(texts[0], ("transcript.partial", "Enikku", "en-IN"))  # language not known yet
        self.assertIn(("dictation.final", "എനിക്ക് ജോലി വേണം.", "ml-IN"), texts)
        self.assertIn(("transcript.partial", "കൊച്ചിയിൽ", "ml-IN"), texts)  # converted live
        self.assertIn(("dictation.final", "Find me jobs.", "en-IN"), texts)  # English stays English
        self.assertNotIn("error", [e["event"] for e in events])  # non-fatal notices are not shown
        self.assertEqual(translit.call_count, 2)

    def test_rejects_bad_token_when_sign_in_is_on(self):
        with patch.object(voice.auth, "auth_enabled", return_value=True), \
                TestClient(_app()) as client, \
                client.websocket_connect("/voice/dictate") as ws:
            ws.send_json({"token": ""})
            reply = ws.receive_json()
        self.assertEqual(reply["event"], "error")
        self.assertTrue(reply["is_fatal"])

    def test_reports_missing_key(self):
        with patch.object(voice.sarvam, "is_configured", return_value=False), \
                TestClient(_app()) as client, \
                client.websocket_connect("/voice/dictate") as ws:
            ws.send_json({"token": None})
            reply = ws.receive_json()
        self.assertIn("Sarvam", reply["message"])

    def test_language_codes(self):
        self.assertEqual(voice._language("ta"), "ta-IN")
        self.assertEqual(voice._language("en-IN"), "en-IN")
        self.assertIsNone(voice._language("xx"))


if __name__ == "__main__":
    unittest.main()
