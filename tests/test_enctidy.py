import io, json, os, sys, tempfile, unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import enctidy as E
JA = "これは文字コードの確認です。\r\n日本語の文章を入れます。\r\n"
class T(unittest.TestCase):
    def setUp(self): self.t = tempfile.TemporaryDirectory(); self.d = Path(self.t.name).resolve() / "proj"; self.d.mkdir()
    def tearDown(self): self.t.cleanup()
    def put(self, n, b): p = self.d / n; p.parent.mkdir(exist_ok=True); p.write_bytes(b); return p
    def go(self, *a):
        o = io.StringIO()
        with redirect_stdout(o), redirect_stderr(o): c = E.main([str(self.d), "--json"] + list(a))
        j = json.loads(o.getvalue()); return c, j, {f["path"]: f for f in j["files"]}
    def snap(self): return {p.relative_to(self.d).as_posix(): p.read_bytes() for p in self.d.rglob("*") if p.is_file()}
    def test_fix_and_restore(self):
        self.put("a.py", ("# coding: shift_jis\r\n" + JA).encode("cp932")); self.put("b.html", ('<meta charset="EUC-JP">\n' + JA).encode("euc_jp")); self.put("c.txt", b"\xef\xbb\xbf" + JA.encode()); self.put("d/e.md", JA.replace("\r\n", "\n").encode()); self.put("f.css", ('@charset "Shift_JIS";\n/* 日本語の説明 */').encode("cp932")); self.put("g.txt", "日本語の文章です\n".encode("iso2022_jp")); self.put("h.txt", "日本語の文章\r\n".encode("utf-16")); self.put("i.png", b"\x89PNG\0\0")
        s = self.snap(); c, j, f = self.go(); self.assertEqual(c, 1); self.assertEqual(self.snap(), s); self.assertEqual([f[x]["encoding"] for x in ("a.py", "b.html", "c.txt", "d/e.md", "g.txt", "h.txt")], ["cp932", "euc_jp", "utf-8-sig", "utf-8", "iso2022_jp", "utf-16"])
        c, j, f = self.go("--fix"); self.assertEqual(c, 0); r = self.snap(); self.assertEqual(r["a.py"], ("# coding: utf-8\n" + JA.replace("\r\n", "\n")).encode()); self.assertTrue(r["b.html"].startswith(b'<meta charset="utf-8">\n')); self.assertEqual(r["c.txt"], JA.replace("\r\n", "\n").encode()); self.assertTrue(r["f.css"].startswith(b'@charset "utf-8"')); self.assertEqual(r["h.txt"], "日本語の文章\n".encode()); self.assertEqual(r["i.png"], s["i.png"])
        self.assertEqual(self.go()[0], 0); self.assertFalse(str(j["backup"]).startswith(str(self.d)))
        with redirect_stdout(io.StringIO()): E.main(["--restore", j["backup"]])
        self.assertEqual(self.snap(), s)
    def test_keep_special(self):
        self.put("run.bat", JA.encode("cp932")); self.put("data.csv", JA.encode("cp932")); s = self.snap(); self.assertEqual(self.go("--fix")[0], 0); self.assertEqual(self.snap(), s); self.go("--fix", "--include", "*.csv", "--bom", "add", "--newline", "crlf"); r = self.snap(); self.assertEqual(r["data.csv"], b"\xef\xbb\xbf" + JA.encode()); self.assertEqual(r["run.bat"], s["run.bat"])
    def test_unmappable_and_unsure(self):
        p = self.put("a.txt", "絵文字😀を含む\n".encode()); c, j, f = self.go("--to", "sjis", "--fix"); self.assertEqual(c, 1); self.assertIn("😀", f["a.txt"]["note"]); self.assertEqual(p.read_bytes(), "絵文字😀を含む\n".encode())
        self.put("a.txt", bytes(range(128, 256))); self.assertEqual(self.go("--fix")[0], 1)
    def test_newline_kinds(self):
        self.put("a.txt", b"a\r\nb\nc\rd"); self.assertEqual(self.go()[2]["a.txt"]["newline"], "混在"); self.go("--fix", "--final-newline"); self.assertEqual(self.snap()["a.txt"], b"a\nb\nc\nd\n")
    def test_detect(self):
        for t in ("申込書の確認", "カタカナのテスト", "氏名と住所を入力してください。", "東京都千代田区"):
            for e in ("cp932", "euc_jp"):
                enc, s, sure = E.detect(t.encode(e))
                if sure: self.assertEqual((enc, s), (e, t))
    @unittest.skipIf(os.name == "nt", "")
    def test_mode_and_symlink(self):
        p = self.put("a.cgi", b"#!/x\r\n"); p.chmod(0o755); out = self.d.parent / "o.txt"; out.write_bytes(b"a\r\n"); (self.d / "l.txt").symlink_to(out); self.go("--fix"); self.assertEqual(p.stat().st_mode & 0o777, 0o755); self.assertEqual(out.read_bytes(), b"a\r\n")
if __name__ == "__main__": unittest.main()
