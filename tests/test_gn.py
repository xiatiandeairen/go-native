"""gn.py 行为测试：python3 -m unittest discover -s tests"""
import json, os, subprocess, sys, tempfile, unittest
from pathlib import Path

GN = Path(__file__).resolve().parent.parent / "skills" / "go-native" / "scripts" / "gn.py"


class GnTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.data, self.cache = root / "data", root / "cache"
        self.today = "2026-12-07"  # 周一
        self.run_ok("init")

    def tearDown(self):
        self.tmp.cleanup()

    def gn(self, *args, today=None):
        env = {**os.environ, "GO_NATIVE_DATA": str(self.data), "XDG_CACHE_HOME": str(self.cache),
               "GO_NATIVE_TODAY": today or self.today}
        r = subprocess.run([sys.executable, str(GN), *args], capture_output=True, text=True, env=env)
        return json.loads(r.stdout)

    def run_ok(self, *args, **kw):
        res = self.gn(*args, **kw)
        self.assertTrue(res["ok"], res)
        return res

    def log(self, entry, **kw):
        return self.run_ok("log", json.dumps(entry), **kw)

    def test_target_from_lowest_measured_with_one_efset(self):
        self.log({"type": "assess", "skill": "writing", "cefr": "B1", "by": "claude"})
        st = self.run_ok("status")
        self.assertEqual(st["level"]["label"], "B1")
        self.assertEqual((st["target"]["band"], st["target"]["line"], st["target"]["gap"]), ("B2", 51, None))
        self.log({"type": "efset", "overall": 48})
        self.assertEqual(self.run_ok("status")["target"]["gap"], 3)

    def test_two_efset_days_set_stable_level_and_next_band(self):
        self.log({"type": "efset", "overall": 63, "date": "2026-11-20"})
        self.log({"type": "efset", "overall": 62, "date": "2026-12-04"})
        st = self.run_ok("status")
        self.assertEqual((st["level"]["label"], st["level"]["source"]), ("C1", "EF SET 两次稳定"))
        self.assertEqual((st["target"]["band"], st["target"]["line"], st["target"]["gap"]), ("C2", 71, 9))
        self.assertFalse(st["target"]["stable"])

    def test_scene_pass_is_derived_from_practice(self):
        sid = self.run_ok("scene", "add", "--kind", "work", "--text", "Email a PM about a delay")["scene"]["id"]
        self.assertEqual(sid, "s001")
        st = self.run_ok("status")
        self.assertTrue(st["week"]["first_lesson"])
        self.log({"type": "practice", "skill": "writing", "minutes": 10, "title": "Delay email", "scene": sid, "pass": True})
        sc = self.run_ok("scene", "list")["scenes"][0]
        self.assertEqual((sc["practiced"], sc["passed"]), (1, self.today))
        st = self.run_ok("status")
        self.assertEqual(st["week"]["new_passed_scenes"], [sid])
        self.assertFalse(st["week"]["first_lesson"])
        self.assertEqual(st["scenes"], {"total": 1, "passed": 1, "never_practiced": 0})

    def test_practice_rejects_unknown_scene_and_pass_without_scene(self):
        bad = self.gn("log", json.dumps({"type": "practice", "skill": "writing", "minutes": 5, "title": "x", "scene": "s009"}))
        self.assertFalse(bad["ok"])
        bad = self.gn("log", json.dumps({"type": "practice", "skill": "writing", "minutes": 5, "title": "x", "pass": True}))
        self.assertFalse(bad["ok"])

    def test_due_defaults_to_three_oldest_first(self):
        for i, day in enumerate(["2026-11-01", "2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05"]):
            self.run_ok("phrase", "add", "--better", f"phrase {i}", today=day)
        due = self.run_ok("due")["due"]
        self.assertEqual([p["自然说法"] for p in due], ["phrase 0", "phrase 1", "phrase 2"])

    def test_notes_are_validated_and_built_into_page(self):
        bad = self.gn("log", json.dumps({"type": "notes", "title": "x", "items": [{"kind": "slang", "term": "a"}]}))
        self.assertFalse(bad["ok"])
        self.log({"type": "notes", "title": "Bug reply", "items": [
            {"kind": "word", "term": "workaround", "meaning": "临时办法"},
            {"kind": "habit", "term": "Could you test it?", "avoid": "please help to test"}]})
        self.assertEqual(self.run_ok("status")["week"]["lessons"], 0)  # 笔记不算一节练习
        self.run_ok("save")
        self.assertIn("workaround", (self.data / "index.html").read_text())

    def test_week_lists_phrases_added_since_monday(self):
        self.run_ok("phrase", "add", "--better", "last week", today="2026-12-06")
        self.run_ok("phrase", "add", "--better", "offload work", today="2026-12-07")
        self.assertEqual(self.run_ok("status", today="2026-12-09")["week"]["new_phrases"], ["offload work"])

    def test_save_builds_page_then_commits_without_remote(self):
        self.log({"type": "assess", "skill": "writing", "cefr": "B1", "by": "claude"})
        res = self.run_ok("save")
        self.assertTrue(Path(res["index"]).exists())
        self.assertTrue(res["committed"])
        self.assertEqual(res["push"], "no-remote")
        self.assertIn("下一档", Path(res["index"]).read_text())

    def test_audio_returns_cached_clip_without_download(self):
        clip = self.cache / "go-native" / "audio" / "u2rYp8AMuSg-15-75.m4a"
        clip.parent.mkdir(parents=True)
        clip.write_bytes(b"fake")
        res = self.run_ok("audio", "https://www.youtube.com/watch?v=u2rYp8AMuSg", "0:15", "75")
        self.assertEqual((res["path"], res["seconds"], res["cached"]), (str(clip), 60, True))

    def test_help_lists_only_tool_commands(self):
        out = subprocess.run([sys.executable, str(GN), "--help"], capture_output=True, text=True).stdout
        cmds = out.splitlines()[1]
        for gone in ("next", "build", "backup"):
            self.assertNotIn(gone, cmds)
        for kept in ("status", "scene", "audio", "save"):
            self.assertIn(kept, cmds)


if __name__ == "__main__":
    unittest.main()
