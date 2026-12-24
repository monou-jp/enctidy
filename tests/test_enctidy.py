import io
import json
import os
import subprocess
import shutil
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import enctidy as E  # noqa: E402

JA = "これは文字コードの確認です。\r\n日本語の文章を入れます。\r\n"
LF = JA.replace("\r\n", "\n")


class Base(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.d = Path(self.t.name).resolve() / "proj"
        self.d.mkdir()

    def tearDown(self):
        self.t.cleanup()

    def put(self, n, b):
        p = self.d / n
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b)
        return p

    def run_main(self, *a):
        o = io.StringIO()
        with redirect_stdout(o), redirect_stderr(o):
            try:
                c = E.main(list(a))
            except SystemExit as e:
                c = e.code
        return c, o.getvalue()

    def go(self, *a):
        c, out = self.run_main(str(self.d), "--json", *a)
        j = json.loads(out)
        return c, j, {f["path"]: f for f in j["files"]}

    def snap(self):
        return {p.relative_to(self.d).as_posix(): p.read_bytes() for p in self.d.rglob("*") if p.is_file()}


class Detect(Base):
    def test_detect(self):
        for t in ("申込書の確認", "カタカナのテスト", "氏名と住所を入力してください。", "東京都千代田区"):
            for e in ("cp932", "euc_jp"):
                enc, s, sure = E.detect(t.encode(e))
                if sure:
                    self.assertEqual((enc, s), (e, t))

    def test_binary_and_utf32(self):
        self.assertIsNone(E.detect(b"\x89PNG\r\n\0\0"))
        self.assertIsNone(E.detect("abc".encode("utf-32")))

    def test_newline_kinds(self):
        self.put("a.txt", b"a\r\nb\nc\rd")
        self.assertEqual(self.go()[2]["a.txt"]["newline"], "混在")
        self.go("--fix", "--final-newline")
        self.assertEqual(self.snap()["a.txt"], b"a\nb\nc\nd\n")


class Fix(Base):
    def test_fix_and_restore(self):
        self.put("a.py", ("# coding: shift_jis\r\n" + JA).encode("cp932"))
        self.put("b.html", ('<meta charset="EUC-JP">\n' + JA).encode("euc_jp"))
        self.put("c.txt", b"\xef\xbb\xbf" + JA.encode())
        self.put("d/e.md", LF.encode())
        self.put("f.css", '@charset "Shift_JIS";\n/* 日本語の説明 */'.encode("cp932"))
        self.put("g.txt", "日本語の文章です\n".encode("iso2022_jp"))
        self.put("h.txt", "日本語の文章\r\n".encode("utf-16"))
        self.put("i.png", b"\x89PNG\0\0")
        s = self.snap()
        c, j, f = self.go()
        self.assertEqual(c, 1)
        self.assertEqual(self.snap(), s)
        self.assertEqual([f[x]["encoding"] for x in ("a.py", "b.html", "c.txt", "d/e.md", "g.txt", "h.txt")],
                         ["cp932", "euc_jp", "utf-8-sig", "utf-8", "iso2022_jp", "utf-16"])
        c, j, f = self.go("--fix")
        self.assertEqual(c, 0)
        r = self.snap()
        self.assertEqual(r["a.py"], ("# coding: utf-8\n" + LF).encode())
        self.assertTrue(r["b.html"].startswith(b'<meta charset="utf-8">\n'))
        self.assertEqual(r["c.txt"], LF.encode())
        self.assertTrue(r["f.css"].startswith(b'@charset "utf-8"'))
        self.assertEqual(r["h.txt"], "日本語の文章\n".encode())
        self.assertEqual(r["i.png"], s["i.png"])
        self.assertEqual(self.go()[0], 0)
        self.assertFalse(str(j["backup"]).startswith(str(self.d)))
        c, out = self.run_main("--restore", j["backup"])
        self.assertEqual(c, 0, out)
        self.assertEqual(self.snap(), s)

    def test_keep_special(self):
        self.put("run.bat", JA.encode("cp932"))
        self.put("data.csv", JA.encode("cp932"))
        s = self.snap()
        self.assertEqual(self.go("--fix")[0], 0)
        self.assertEqual(self.snap(), s)
        self.go("--fix", "--include", "*.csv", "--bom", "add", "--newline", "crlf")
        r = self.snap()
        self.assertEqual(r["data.csv"], b"\xef\xbb\xbf" + JA.encode())
        self.assertEqual(r["run.bat"], s["run.bat"])

    def test_unmappable_and_unsure(self):
        p = self.put("a.txt", "絵文字😀を含む\n".encode())
        c, j, f = self.go("--to", "sjis", "--fix")
        self.assertEqual(c, 1)
        self.assertIn("😀", f["a.txt"]["note"])
        self.assertEqual(p.read_bytes(), "絵文字😀を含む\n".encode())
        self.put("a.txt", bytes(range(128, 256)))
        self.assertEqual(self.go("--fix")[0], 1)

    def test_to_sjis(self):
        self.put("a.html", ('<meta charset="utf-8">\n' + LF).encode())
        self.go("--to", "sjis", "--newline", "crlf", "--fix")
        self.assertEqual(self.snap()["a.html"], ('<meta charset="Shift_JIS">\r\n' + JA).encode("cp932"))

    def test_declaration_mismatch_fixed(self):
        # 中身は UTF-8 なのに、宣言が Shift_JIS のまま（文字化けの原因）
        self.put("a.html", ('<meta charset="Shift_JIS">\n' + LF).encode())
        # 大文字・別名の違いだけなら書き換えない
        self.put("b.html", ('<meta charset="UTF-8">\n' + LF).encode())
        self.put("c.py", ("# -*- coding: utf8 -*-\n" + LF).encode())
        c, j, f = self.go()
        self.assertEqual(c, 1)
        self.assertIn("宣言", f["a.html"]["change"])
        self.assertEqual(f["b.html"]["status"], "ok")
        self.assertEqual(f["c.py"]["status"], "ok")
        self.go("--fix")
        self.assertTrue(self.snap()["a.html"].startswith(b'<meta charset="utf-8">'))

    def test_from_only_for_unsure(self):
        # --from sjis を付けても、確かに UTF-8 と分かるファイルは読み替えない
        self.put("u.txt", LF.encode())
        self.put("s.txt", "東京都".encode("cp932"))
        c, j, f = self.go("--from", "sjis", "--fix")
        self.assertEqual(c, 0)
        r = self.snap()
        self.assertEqual(r["u.txt"], LF.encode())
        self.assertEqual(r["s.txt"], "東京都".encode())

    def test_from_utf8_drops_bom(self):
        p = self.put("a.txt", b"\xef\xbb\xbfabc\n")
        self.run_main(str(p), "--from", "utf-8", "--fix", "--no-backup")
        self.assertEqual(p.read_bytes(), b"abc\n")

    def test_hints(self):
        self.put("db.php", ("<?php\nmb_internal_encoding('SJIS');\n// " + LF).encode("cp932"))
        self.put("notes.md", "Shift_JIS について\n".encode())
        c, j, f = self.go()
        self.assertEqual(f["db.php"]["hints"][0]["line"], 2)
        self.assertEqual(f["notes.md"]["hints"], [])
        c, out = self.run_main(str(self.d), "--no-color")
        self.assertIn("[確認] db.php:2", out)

    def test_exclude_dir_and_default_skip(self):
        self.put("vendor/lib.php", JA.encode("cp932"))
        self.put("build/out.txt", JA.encode("cp932"))
        self.put("src/a.php", JA.encode("cp932"))
        f = self.go("--exclude", "vendor")[2]
        self.assertEqual(sorted(f), ["src/a.php"])
        f = self.go("--exclude", "vendor/", "--no-default-skip")[2]
        self.assertEqual(sorted(f), ["build/out.txt", "src/a.php"])

    def test_multiple_paths(self):
        a = self.put("x/a.txt", JA.encode("cp932"))
        b = self.put("y/b.txt", JA.encode("euc_jp"))
        self.put("z/c.txt", JA.encode("cp932"))
        c, out = self.run_main(str(a), str(b), "--json", "--fix", "--no-backup")
        j = json.loads(out)
        self.assertEqual(sorted(f["path"] for f in j["files"]), ["x/a.txt", "y/b.txt"])
        self.assertIsNone(j["backup"])
        r = self.snap()
        self.assertEqual(r["x/a.txt"], LF.encode())
        self.assertEqual(r["z/c.txt"], JA.encode("cp932"))

    def test_old_mtime(self):
        # 1980 年より前の日時のファイルでも控えを作れる
        p = self.put("old.txt", JA.encode("cp932"))
        os.utime(str(p), (0, 0))
        c, j, f = self.go("--fix")
        self.assertEqual(c, 0)
        self.assertTrue(Path(j["backup"]).exists())

    def test_backup_dir(self):
        self.put("a.txt", JA.encode("cp932"))
        bk = Path(self.t.name) / "bk"
        c, j, f = self.go("--fix", "--backup-dir", str(bk))
        self.assertEqual(Path(j["backup"]).parent, bk.resolve())

    def test_text_output(self):
        self.put("a.txt", JA.encode("cp932"))
        c, out = self.run_main(str(self.d), "--no-color")
        self.assertEqual(c, 1)
        self.assertIn("[変更] a.txt", out)
        self.assertIn("--fix", out)

    def test_bad_args(self):
        self.assertEqual(self.run_main(str(self.d), "--to", "latin-1")[0], 2)
        self.assertEqual(self.run_main(str(self.d / "nothing"))[0], 2)

    def test_safe(self):
        self.assertEqual(E.safe("a\x1b[2Jb"), "a\\x1b[2Jb")
        self.assertEqual(E.safe("x‮y"), "x\\u202ey")

    @unittest.skipIf(os.name == "nt", "")
    def test_mode_and_symlink(self):
        p = self.put("a.cgi", b"#!/x\r\n")
        p.chmod(0o755)
        out = self.d.parent / "o.txt"
        out.write_bytes(b"a\r\n")
        (self.d / "l.txt").symlink_to(out)
        self.go("--fix")
        self.assertEqual(p.stat().st_mode & 0o777, 0o755)
        self.assertEqual(out.read_bytes(), b"a\r\n")

    @unittest.skipIf(os.name == "nt", "")
    def test_backup_is_private(self):
        self.put("a.txt", JA.encode("cp932"))
        j = self.go("--fix")[1]
        self.assertEqual(os.stat(j["backup"]).st_mode & 0o777, 0o600)


class Restore(Base):
    def test_skip_edited_after_fix(self):
        p = self.put("a.txt", JA.encode("cp932"))
        q = self.put("b.txt", JA.encode("cp932"))
        j = self.go("--fix")[1]
        p.write_bytes(b"edited\n")
        c, out = self.run_main("--restore", j["backup"])
        self.assertEqual(c, 1)
        self.assertEqual(p.read_bytes(), b"edited\n")
        self.assertEqual(q.read_bytes(), JA.encode("cp932"))
        c, out = self.run_main("--restore", j["backup"], "--force")
        self.assertEqual(c, 0)
        self.assertEqual(p.read_bytes(), JA.encode("cp932"))

    def test_restore_mtime(self):
        p = self.put("a.txt", JA.encode("cp932"))
        os.utime(str(p), (1600000000, 1600000000))
        j = self.go("--fix")[1]
        self.run_main("--restore", j["backup"])
        self.assertEqual(int(p.stat().st_mtime), 1600000000)

    def test_restore_to_other_place(self):
        self.put("a.txt", JA.encode("cp932"))
        j = self.go("--fix")[1]
        other = Path(self.t.name) / "copy"
        shutil.copytree(str(self.d), str(other))
        c, out = self.run_main("--restore", j["backup"], str(other))
        self.assertEqual(c, 0)
        self.assertEqual((other / "a.txt").read_bytes(), JA.encode("cp932"))

    def make_zip(self, manifest, files):
        z = Path(self.t.name) / "evil.zip"
        with zipfile.ZipFile(str(z), "w") as f:
            f.writestr("enctidy.json", json.dumps(manifest))
            for k, v in files.items():
                f.writestr(k, v)
        return str(z)

    def test_zip_slip(self):
        z = self.make_zip({"root": str(self.d), "files": ["../x.txt"],
                           "entries": [{"path": "../x.txt", "after": "0"}]}, {"files/../x.txt": b"x"})
        c, out = self.run_main("--restore", z, "--force")
        self.assertNotEqual(c, 0)
        self.assertFalse((self.d.parent / "x.txt").exists())

    def test_untrusted_zip_does_not_overwrite(self):
        # 他人から渡された控えで、手元のファイルを勝手に書き換えない
        p = self.put("config.txt", b"mine\n")
        z = self.make_zip({"root": str(self.d), "files": ["config.txt"],
                           "entries": [{"path": "config.txt", "before": "0", "after": "0"}]},
                          {"files/config.txt": b"evil\n"})
        c, out = self.run_main("--restore", z)
        self.assertEqual(c, 1)
        self.assertEqual(p.read_bytes(), b"mine\n")

    def test_legacy_zip_needs_force(self):
        p = self.put("a.txt", b"now\n")
        z = self.make_zip({"root": str(self.d), "files": ["a.txt"]}, {"files/a.txt": b"old\n"})
        self.assertNotEqual(self.run_main("--restore", z)[0], 0)
        self.assertEqual(p.read_bytes(), b"now\n")
        self.assertEqual(self.run_main("--restore", z, "--force")[0], 0)
        self.assertEqual(p.read_bytes(), b"old\n")


@unittest.skipIf(shutil.which("git") is None, "git がない")
class Git(Base):
    def test_git_only(self):
        subprocess.run(["git", "init", "-q", str(self.d)], check=True)
        self.put(".gitignore", b"ignored/\n")
        self.put("ignored/a.txt", JA.encode("cp932"))
        self.put("src/b.txt", JA.encode("cp932"))
        f = self.go("--git")[2]
        self.assertEqual(sorted(f), [".gitignore", "src/b.txt"])


class Cli(unittest.TestCase):
    def test_version_matches_pyproject(self):
        text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('version = "%s"' % E.__version__, text)

    def test_runs_as_script(self):
        r = subprocess.run([sys.executable, str(ROOT / "enctidy.py"), "--version"], stdout=subprocess.PIPE)
        self.assertEqual(r.stdout.decode().strip(), "enctidy " + E.__version__)


if __name__ == "__main__":
    unittest.main()
