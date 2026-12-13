import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from notewright import cli, taste


class Preferences(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        env = patch.dict(os.environ, {"NOTEWRIGHT_HOME": str(self.root)})
        env.start()
        self.addCleanup(env.stop)

    def command(self, *args, success=True):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = cli.main(list(args))
        self.assertEqual(code, 0 if success else 2, buf.getvalue())
        return json.loads(buf.getvalue())

    def test_live_link_cache_and_overlay(self):
        self.assertEqual(self.command("taste", "show")["taste"]["status"], "off")
        log = self.root / "평가 기록.md"
        log.write_text("old", encoding="utf-8-sig")
        self.command("taste", "link", str(log))
        for _ in range(2):
            self.command("taste", "add", "Keep drums", "--song", "Example", "--avoid", "3-2-1")
        self.assertEqual(log.read_text(encoding="utf-8-sig"), "old")
        cache = self.root / "setup.json"
        cache.write_text(json.dumps({"result": {"ok": True}, "fingerprint": "test"}), encoding="utf-8")
        with patch.object(cli, "_fingerprint", return_value="test"):
            self.assertEqual(self.command("setup")["taste"]["log"], "old")
            log.write_text("newer reaction", encoding="utf-8")
            view = self.command("setup")
            self.assertTrue(view["cached"])
            self.assertEqual(view["taste"]["log"], "newer reaction")
            self.assertEqual(len(view["taste"]["recent"]), 1)
            self.assertNotIn("reaction", cache.read_text(encoding="utf-8"))
        log.unlink()
        self.assertEqual(self.command("taste", "show", success=False)["taste"]["status"], "source-unavailable")
        view = self.command("taste", "unlink")["taste"]
        self.assertEqual(view["avoid"], ["321"])
        self.assertNotIn("log", view)

    def test_reject_bad_inputs_without_replacing_link(self):
        path = self.root / "feedback.txt"
        path.write_text("valid", encoding="utf-8")
        self.command("taste", "link", str(path))
        self.command("taste", "link", "missing.md", success=False)
        self.command("taste", "add", "comment", "--avoid", "120", success=False)
        self.assertEqual(self.command("taste", "show")["taste"]["log"], "valid")
        (self.root / "taste.json").write_text("{", encoding="utf-8")
        self.assertEqual(taste.brief()["status"], "profile-unreadable")

    def test_literal_reduced_and_repeat_matches(self):
        self.command("taste", "add", "private reaction", "--avoid", "124432", "--avoid", "12432", "--avoid", "432")
        notes = [[i, .9, k, .8] for i, k in enumerate([60, 62, 65, 65, 64, 62])]
        notes.append([4.5, .2, 61, .6])
        meta = dict(key="C major", loop=8, barStarts=[0, 4], tracks=[
            dict(name="Solo", notes=notes, drums=False),
            dict(name="Muted", notes=notes, drums=False, mute=True, layer="Melody"),
            dict(name="Kit", notes=notes, drums=True)])
        result = taste.review(meta, "Solo")
        self.assertEqual(result["checked"], ["Solo"])
        self.assertNotIn("private reaction", json.dumps(result))
        self.assertTrue(any(m["degrees"] == "124432" and m["minimumBeats"] == .5 and
                            m["fromBar"] == 1 and m["toBar"] == 2 for m in result["matches"]))
        self.assertTrue(any(m["degrees"] == "12432" and m["collapsedRepeats"] for m in result["matches"]))
        notes.pop()
        self.assertTrue(any(m["degrees"] == "124432" and not m["minimumBeats"]
                            for m in taste.review(meta, "Solo")["matches"]))
        meta["keys"] = [{"beat": 4, "key": "D minor"}]
        self.assertFalse(taste.review(meta, "Solo")["matches"])
        meta["key"] = "C major pentatonic"
        self.assertEqual(taste.review(meta, "Solo")["skippedKeyRegions"], [[0, 4]])

    def test_watch_counts_independent_uses_in_each_section(self):
        self.command("taste", "add", "fixture", "--watch", "123", "--avoid", "432")
        notes = [[i, .9, k, .8] for i, k in enumerate([60,62,64,60,62,64,60,62,64])]
        meta = dict(key="C major", loop=12, barStarts=[0,3,6,9], sections=[
            dict(name="A", beat=0), dict(name="A", beat=6)],
            tracks=[dict(name="Solo", notes=notes, drums=False)])
        a, b = taste.review(meta, "Solo")["usage"]
        self.assertEqual((a["literal"], a["bars"], a["repeated"]), (2, [1,2], True))
        self.assertEqual((b["literal"], b["sectionBeat"], b["repeated"]), (1, 6, False))
        notes.insert(1, [.45, .17, 61, .65])
        a, b = taste.review(meta, "Solo")["usage"]
        self.assertEqual((a["literal"], a["reducedOnly"]), (1, 1))
        meta["keys"] = [{"beat": 3, "key": "C major"}]
        self.assertFalse(any(r["repeated"] for r in taste.review(meta, "Solo")["usage"]))

    def test_overlapping_reductions_are_one_use(self):
        self.command("taste", "add", "fixture", "--watch", "123")
        notes = [[i, d, k, .7] for i, (d,k) in enumerate([(.9,60),(.2,60),(.9,62),(.9,64)])]
        meta = dict(key="C major", loop=4, barStarts=[0],
                    tracks=[dict(name="Solo", notes=notes, drums=False)])
        r = taste.review(meta, "Solo")
        self.assertGreater(len(r["matches"]), 1)
        self.assertEqual((r["usage"][0]["literal"], r["usage"][0]["reducedOnly"]), (1, 0))

    def test_check_and_privacy(self):
        data = dict(title="Tiny fixture", key="D minor", bpm=87, meter=4, lead="Line",
                    instruments={"keys": "synth:organ"}, tracks={"Line": {"instrument": "keys"}},
                    sections=[{"name": "Test", "bars": 1, "play": {"Line": {"melody": "G4:1 F4:1 E4:2"}}}])
        f = self.root / "fixture.json"
        f.write_text(json.dumps(data), encoding="utf-8")
        self.assertNotIn("tasteReview", self.command("check", str(f))["music"])
        self.command("taste", "add", "not in the export", "--avoid", "432")
        report = self.command("check", str(f))
        self.assertNotIn("not in the export", json.dumps(report))
        self.assertEqual(report["music"]["tasteReview"]["matches"][0]["degrees"], "432")
