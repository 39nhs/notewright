import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from notewright import cli, reference_analysis as analysis


class Library(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        env = patch.dict(os.environ, {"NOTEWRIGHT_HOME": folder.name})
        env.start()
        self.addCleanup(env.stop)

    def command(self, *args, success=True):
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            code = cli.main(list(map(str, args)))
        self.assertEqual(code, 0 if success else 2, stream.getvalue())
        return json.loads(stream.getvalue())

    def refs(self, *args, **kw):
        return self.command("refs", *args, **kw)

    def test_sources_scope_and_removal(self):
        self.refs("add", "산책", "--edition", "live", "--tags", "피아노", "--note", "조용한 부분")
        self.assertEqual(self.refs("list")["songs"][0]["status"], "waiting")
        self.refs("observe", 1, "추측", "--via", "web", success=False)
        self.refs("observe", 1, "추측", "--via", "heard", success=False)
        self.refs("observe", 1, "다른 곡", "--via", "web", "--url", "https://example.org", "--edition", "demo", success=False)
        self.refs("observe", 1, "solo", "--via", "web", "--url", "https://example.org", "--edition", "live")
        observed = self.refs("observe", 1, "쉼", "--via", "heard", "--at", "10-12s", "--idea", "여백")["item"]
        self.assertEqual([i["via"] for i in self.refs("show", 1)["items"]], ["user", "web", "heard"])
        self.assertEqual(self.refs("ideas", "피아노")["ideas"][0]["state"], "suggestion")
        self.assertFalse(self.refs("ideas", "피아노", "--off")["ideas"])
        self.assertFalse(self.refs("ideas", "rock")["ideas"])
        self.refs("review", observed, "like", success=False)
        self.refs("review", observed, "like", "--quote", "여백 좋아", "--tags", "피아노")
        self.refs("remove", "song", 1)
        self.assertEqual(self.refs("ideas", "피아노")["ideas"][0]["quote"], "여백 좋아")
        self.assertEqual(len(self.refs("items")["items"]), 1)
        self.refs("remove", "item", observed)
        self.assertFalse(self.refs("ideas", "피아노")["ideas"])

    def test_family_dedup_and_rejection(self):
        for version in ("a", "b"):
            song = self.refs("add", "Walking", "--edition", version)["songs"][0]["id"]
            item = self.refs("observe", song, "rests", "--via", "heard", "--at", "4s", "--idea", "space")["item"]
        self.assertEqual(self.refs("compare")["techniques"][0]["distinctWorks"], 1)
        self.refs("review", item, "reject")
        self.assertFalse(self.refs("ideas", "Walking")["ideas"])
        self.refs("remove", "song", 1)
        self.refs("remove", "song", 2)
        self.assertFalse(self.refs("items")["items"])

    def test_checkpoint_and_attach(self):
        f = self.home / "A.wav"
        f.write_bytes(b"mock")
        self.refs("add", "A")
        self.refs("attach", 1, f)
        self.assertEqual(self.refs("add", f)["songs"][0]["id"], 1)
        measurement = {"via": "wave", "sections": [{"seconds": [0, 10], "levelDb": -10, "brightHz": 1200},
                                                 {"seconds": [10, 20], "levelDb": -18, "brightHz": 900}]}
        with patch.object(analysis, "measure", return_value=measurement) as measure:
            with patch.object(analysis, "transitions", side_effect=KeyboardInterrupt):
                with self.assertRaises(KeyboardInterrupt):
                    self.refs("resume")
            self.assertEqual(self.refs("list")["songs"][0]["status"], "measured")
            self.refs("resume")
            self.refs("resume")
            measure.assert_called_once()
        self.assertEqual(len(self.refs("items")["items"]), 1)
        self.refs("remove", "song", 1)
        self.assertTrue(f.exists())
        self.assertFalse(self.refs("items")["items"])

    def test_batch_musicxml(self):
        f = self.home / "곡.musicxml"
        xml = "<score-partwise><part id='p'>"
        for steps in ("CDE", "CEC"):
            xml += "<measure>" + "".join(f"<note><pitch><step>{s}</step><octave>4</octave></pitch>"
                                         "<duration>1</duration></note>" for s in steps) + "</measure>"
        f.write_text(xml + "</part></score-partwise>")
        missing = self.home / "later.mid"
        self.refs("add", missing, f, f)
        songs = self.refs("resume", success=False)["songs"]
        self.assertEqual([s["status"] for s in songs], ["retry", "ready"])
        self.assertEqual(self.refs("show", 2)["items"][0]["via"], "musicxml")
        self.refs("resume", 2)
        self.assertEqual(len(self.refs("items")["items"]), 1)

    def test_all_ignores_the_limits(self):
        for n in range(25):
            song = self.refs("add", f"Song {n}", "--tags", "ambient")["songs"][0]["id"]
            for part in ("intro", "outro"):
                item = self.refs("observe", song, part, "--via", "heard", "--at", "4s", "--idea", f"{part} {n}")["item"]
        self.refs("review", item, "reject")
        self.assertEqual(len(self.refs("ideas", "ambient")["ideas"]), 4)
        self.assertEqual(len(self.refs("ideas", "ambient", "--limit", 20)["ideas"]), 20)
        self.assertEqual(len(self.refs("ideas", "ambient", "--all")["ideas"]), 49)
        self.assertFalse(self.refs("ideas", "rock", "--all")["ideas"])

    def test_history_and_feedback(self):
        self.refs("log", "x", "--version", "v1", "--brief", "ambient", "--applied", "theme", "--output", "x.wav")
        key = self.refs("feedback", 1, "dislike", "too long", "--at", "1:00")["item"]
        self.assertFalse(self.refs("ideas", "long", "--project", "y")["ideas"])
        self.refs("review", key, "dislike", "--quote", "too loud")
        self.assertEqual(self.refs("ideas", "theme", "--project", "x")["ideas"][0]["detail"], "too loud")
        self.refs("log", "x", "--version", "v2", "--brief", "ambient", "--used", key,
                  "--applied", "quieter strings", "--output", "x2.wav")
        history = self.refs("history", "x")["runs"]
        self.assertEqual(history[0]["feedback"][0]["id"], history[1]["used"][0])
        self.refs("feedback", 1, "like", "nice bass", "--shared", "--tags", "ambient")
        self.assertEqual(len(self.refs("ideas", "ambient", "--project", "y")["ideas"]), 1)

    def test_technical(self):
        (self.home / "setup.json").write_text(json.dumps({"result": {"ok": True}, "fingerprint": "test"}))
        with patch.object(cli, "_fingerprint", return_value="test"), patch.object(cli.taste, "brief", side_effect=AssertionError):
            self.assertNotIn("taste", self.command("setup", "--technical"))
        with patch.object(cli, "_compile", return_value=({}, {})), patch.object(cli, "_summary", return_value={"warnings": []}):
            self.assertEqual(self.command("check", "x", "--technical"), {"warnings": [], "ok": True})
