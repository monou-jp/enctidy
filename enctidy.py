#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""enctidy - 文字コード・改行コード・BOM の混在を見つけて、そろえるツール

使い方:
    python3 enctidy.py                      今のフォルダの状態を一覧にする（何も変えない）
    python3 enctidy.py --fix                UTF-8（BOMなし）・LF にそろえる（控えを ZIP に残す）
    python3 enctidy.py --restore 控え.zip    そろえる前に戻す

標準ライブラリだけで動きます。このファイル1つをコピーすれば使えます。
"""
import argparse
import codecs
import datetime as dt
import fnmatch
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unicodedata
import zipfile
from pathlib import Path

__version__ = "1.1.0"

SKIP_DIRS = {".git", ".hg", ".svn", ".idea", ".vscode", "node_modules", "venv", ".venv", "__pycache__", ".tox", ".nox",
             "dist", "build", "site-packages", ".mypy_cache", ".pytest_cache", ".ruff_cache"}
TEXT = {".py", ".pyw", ".cgi", ".pl", ".pm", ".php", ".inc", ".rb", ".js", ".mjs", ".cjs", ".ts", ".jsx", ".tsx", ".vue",
        ".css", ".scss", ".sass", ".less", ".html", ".htm", ".xhtml", ".shtml", ".xml", ".svg", ".json", ".yml", ".yaml",
        ".toml", ".ini", ".cfg", ".conf", ".properties", ".md", ".rst", ".txt", ".sql", ".sh", ".bash", ".tpl", ".twig",
        ".j2", ".jinja", ".java", ".kt", ".c", ".h", ".cpp", ".hpp", ".cs", ".go", ".rs", ".swift", ".vb", ".bas", ".csv",
        ".tsv", ".bat", ".cmd", ".ps1", ".vbs", ".htaccess", ".gitignore", ".gitattributes", ".editorconfig", ".log"}
NAMES = {".htaccess", ".gitignore", ".gitattributes", ".editorconfig", "makefile", "dockerfile", "license", "readme",
         "requirements.txt"}
# 文字コードや改行を変えると動かなくなることがあるもの。--include で明示されたときだけ変える
KEEP = {".bat": "コマンドプロンプト用（Shift_JIS・CRLF が必要なことがある）",
        ".cmd": "コマンドプロンプト用（Shift_JIS・CRLF が必要なことがある）",
        ".ps1": "PowerShell 用（BOM が必要なことがある）",
        ".vbs": "VBScript 用（Shift_JIS が必要）",
        ".csv": "データ（Excel や取り込み先の都合がある）",
        ".tsv": "データ（取り込み先の都合がある）",
        ".log": "記録"}
# 文章のファイル。中に「Shift_JIS」と書いてあっても設定ではないので、[確認] の対象にしない
PROSE = {".md", ".rst", ".txt", ".log", ".csv", ".tsv"}
LABEL = {"ascii": "ASCII", "utf-8": "UTF-8", "utf-8-sig": "UTF-8 BOM付", "cp932": "Shift_JIS", "euc_jp": "EUC-JP",
         "iso2022_jp": "JIS", "utf-16": "UTF-16"}
ALIAS = {"utf8": "utf-8", "utf-8": "utf-8", "sjis": "cp932", "shift_jis": "cp932", "shift-jis": "cp932",
         "cp932": "cp932", "ms932": "cp932", "windows-31j": "cp932", "euc": "euc_jp", "euc-jp": "euc_jp",
         "euc_jp": "euc_jp", "eucjp": "euc_jp", "jis": "iso2022_jp", "iso-2022-jp": "iso2022_jp",
         "iso2022_jp": "iso2022_jp", "utf-16": "utf-16", "utf16": "utf-16"}
WRITABLE = ("utf-8", "cp932", "euc_jp")          # --to に指定できるもの（宣言の書き換えに対応しているもの）
DECL = {"utf-8": "utf-8", "cp932": "Shift_JIS", "euc_jp": "EUC-JP"}
PY_DECL = {"utf-8": "utf-8", "cp932": "cp932", "euc_jp": "euc_jp"}
SJIS_NAMES = {"shift-jis", "shiftjis", "sjis", "x-sjis", "sjis-win", "cp932", "ms932", "windows-31j", "ms-kanji",
              "csshiftjis", "csWindows31J".lower()}
EUC_NAMES = {"euc-jp", "eucjp", "euc", "x-euc-jp", "ujis", "eucjp-win", "eucjp-ms"}
LEGACY = re.compile(r"(?i)(?<![\w-])(shift[_-]?jis|x-sjis|sjis-win|sjis|cp932|ms932|windows-31j|"
                    r"euc[_-]?jp(?:-win|-ms)?|ujis)(?![\w-])")
BOM = b"\xef\xbb\xbf"
UNSAFE = re.compile("[\x00-\x1f\x7f-\x9f​-‏‪-‮⁦-⁩]")


def safe(s):
    """端末に出す前に制御文字を見える形にする（ファイル名に紛れた ESC などで画面を乗っ取られないように）"""
    return UNSAFE.sub(lambda m: "\\x%02x" % ord(m.group()) if ord(m.group()) < 0x100 else "\\u%04x" % ord(m.group()), s)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def canon(name):
    """宣言に書かれた文字コード名を、enctidy の名前にそろえる。知らない名前は None"""
    n = name.strip().lower().replace("_", "-")
    if n in SJIS_NAMES:
        return "cp932"
    if n in EUC_NAMES:
        return "euc_jp"
    if n in ("utf-8", "utf8"):
        return "utf-8"
    try:
        return codecs.lookup(n).name
    except LookupError:
        return None


def score(s):
    """日本語として自然な文字の割合。読み違えると、半角カナや珍しい漢字が増える"""
    x = [c for c in s if ord(c) > 0x7F]
    if not x:
        return 1.0
    good = sum("぀" <= c <= "ヿ" or c in "、。・「」ー（）！？" for c in x)
    bad = sum("｡" <= c <= "ﾟ" or "" <= c <= "" for c in x)
    return (good - 2 * bad) / len(x)


def detect(raw):
    """(文字コード, 本文, 確か) を返す。文字ファイルでなければ None"""
    if raw.startswith(BOM):
        try:
            return "utf-8-sig", raw.decode("utf-8-sig"), True
        except UnicodeDecodeError:
            return None
    if raw[:4] in (b"\xff\xfe\0\0", b"\0\0\xfe\xff"):     # UTF-32 は扱わない
        return None
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            return "utf-16", raw.decode("utf-16"), True
        except UnicodeDecodeError:
            return None
    if b"\0" in raw:
        return None
    if b"\x1b$" in raw or b"\x1b(" in raw:
        try:
            return "iso2022_jp", raw.decode("iso2022_jp"), True
        except UnicodeDecodeError:
            pass
    for enc in ("ascii", "utf-8"):
        try:
            return enc, raw.decode(enc), True
        except UnicodeDecodeError:
            pass
    got = []
    for enc in ("cp932", "euc_jp"):
        try:
            t = raw.decode(enc)
            got.append((score(t), enc, t))
        except UnicodeDecodeError:
            pass
    if not got:
        return None
    got.sort(reverse=True)
    sure = len(got) == 1 or got[0][0] - got[1][0] > 0.2
    return got[0][1], got[0][2], sure


def newline_of(t):
    crlf = t.count("\r\n")
    lf, cr = t.count("\n") - crlf, t.count("\r") - crlf
    kinds = [n for n, c in (("CRLF", crlf), ("LF", lf), ("CR", cr)) if c]
    return "なし" if not kinds else kinds[0] if len(kinds) == 1 else "混在"


def redeclare(text, enc, suffix):
    """ファイルの中に書かれた文字コードの宣言を、実際の文字コード enc に合わせる。

    すでに合っている宣言（大文字・小文字や別名の違いだけのもの）は書き換えない。
    """
    s = suffix.lower()

    def fix(name, m):
        return m.group(1) + name if canon(m.group(2)) != enc else m.group(0)

    if s in (".py", ".pyw", ".cgi"):
        lines = text.split("\n", 2)
        for i in range(min(2, len(lines))):
            if re.match(r"^[ \t\f]*#.*?coding[:=]", lines[i]):
                lines[i] = re.sub(r"(coding[:=][ \t]*)([-\w.]+)", lambda m: fix(PY_DECL[enc], m), lines[i], count=1)
                break
        text = "\n".join(lines)
    if s in (".html", ".htm", ".xhtml", ".shtml", ".php", ".inc", ".tpl", ".twig", ".j2", ".jinja", ".cgi", ".vue"):
        text = re.sub(r"(?i)(<meta\b[^>]*?charset\s*=\s*[\"']?)([-\w]+)", lambda m: fix(DECL[enc], m), text)
    if s in (".xml", ".xhtml", ".svg", ".html", ".htm"):
        text = re.sub(r"(?i)^(﻿?\s*<\?xml\b[^>]*?encoding\s*=\s*[\"'])([-\w]+)", lambda m: fix(DECL[enc], m), text)
    if s in (".css", ".scss", ".less"):
        text = re.sub(r"(?i)^(﻿?\s*@charset\s+[\"'])([-\w]+)", lambda m: fix(DECL[enc], m), text)
    return text


def hints(text, to, path):
    """そろえたあとも、プログラムの中に古い文字コードの指定が残っている行を探す"""
    if path.suffix.lower() in PROSE or path.name.lower().startswith(("readme", "license", "changelog")):
        return []
    out = []
    for n, line in enumerate(text.split("\n"), 1):
        m = LEGACY.search(line)
        if m and canon(m.group(1)) != to:
            out.append({"line": n, "text": line.strip()[:80]})
    return out


def matches(rel, name, patterns):
    return any(fnmatch.fnmatch(rel, g) or fnmatch.fnmatch(name, g) for g in patterns)


def git_files(d):
    """Git が管理しているファイル（無視していないもの）だけを返す"""
    try:
        out = subprocess.run(["git", "-C", str(d), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        raise SystemExit("enctidy: --git を使えません（Git が入っていないか、Git の管理下ではありません）: %s" % d)
    return {(d / x).resolve() for x in out.decode("utf-8", "surrogateescape").split("\0") if x}


def base_of(paths):
    """複数の場所に共通するフォルダ（控えの ZIP や一覧の表示の基準）"""
    dirs = [str(p if p.is_dir() else p.parent) for p in paths]
    try:
        return Path(os.path.commonpath(dirs))
    except ValueError:
        raise SystemExit("enctidy: 別のドライブにある場所は、一度に指定できません")


def targets(paths, base, a):
    """(パス, 基準からの相対パス, 明示されたか) を順に返す"""
    seen = set()
    excl = [g.rstrip("/") for g in a.exclude]
    skip = set() if a.no_default_skip else SKIP_DIRS
    for root in paths:
        if root.is_file():
            if root not in seen:
                seen.add(root)
                yield root, root.relative_to(base).as_posix(), len(paths) == 1
            continue
        allowed = git_files(root) if a.git else None
        for d, ds, fs in os.walk(str(root)):
            dpath = Path(d)
            ds[:] = sorted(x for x in ds if x not in skip
                           and not matches((dpath / x).relative_to(base).as_posix(), x, excl))
            for f in sorted(fs):
                p = dpath / f
                rel = p.relative_to(base).as_posix()
                if p in seen or p.is_symlink() or f.startswith(".enctidy-") or matches(rel, f, excl):
                    continue
                if allowed is not None and p not in allowed:
                    continue
                named = matches(rel, f, a.include)
                if a.include and not named:
                    continue
                if named or p.suffix.lower() in TEXT or f.lower() in NAMES:
                    seen.add(p)
                    yield p, rel, False


def plan(p, rel, explicit, a):
    """1ファイルを調べ、変えるなら変換後のバイト列も用意する"""
    r = {"path": rel, "file": p, "enc": "", "nl": "", "new": None, "note": "", "level": "", "to": "", "sha": "",
         "hints": []}
    try:
        if p.stat().st_size > a.max_mb * 1048576:
            return dict(r, note="大きすぎるため対象外（--max-mb で変えられます）", level="skip")
        raw = p.read_bytes()
    except OSError as e:
        return dict(r, note="読めない（%s）" % e.strerror, level="ng")
    if not raw:
        return None
    r["sha"] = sha(raw)
    got = detect(raw)
    # --from は「判定できない・自信がない・Shift_JIS と EUC-JP の取り違え」のときだけ使う。
    # UTF-8 や BOM 付きなど、確かに判定できたものまで読み替えると文字化けするため
    if a.src and (not got or not got[2] or got[0] in ("cp932", "euc_jp")):
        try:
            text = raw.decode(a.src)
        except UnicodeDecodeError:
            return dict(r, note="%s として読めない" % LABEL.get(a.src, a.src), level="ng")
        got = (a.src, text[1:] if text.startswith("﻿") else text, True)
    if not got:
        if b"\0" in raw[:4096]:
            return None
        return dict(r, enc="不明", note="文字コードを判定できない。--from で文字コードを指定する", level="ng")
    enc, text, sure = got
    r.update(enc=enc, nl=newline_of(text))
    explicit = explicit or matches(rel, p.name, a.include)
    if p.suffix.lower() in KEEP and not explicit:
        return dict(r, note="変えない: " + KEEP[p.suffix.lower()], level="keep")
    if not sure:
        return dict(r, note="判定に自信がないため変えない。--from で文字コードを指定する", level="ng")
    new = text
    if a.newline != "keep":
        new = re.sub(r"\r\n|\r|\n", "\n", new)
    declared = redeclare(new, a.to, p.suffix)
    redecl = declared != new
    new = declared
    if a.final_newline and new and not new.endswith(("\n", "\r")):
        new += "\n"
    if a.newline == "crlf":
        new = new.replace("\n", "\r\n")
    r["hints"] = hints(new, a.to, p)
    try:
        data = new.encode(a.to)
    except UnicodeEncodeError:
        bad = sorted({c for c in new if not can(c, a.to)})
        return dict(r, note="%s で表せない文字があるため変えない: %s" % (LABEL[a.to], " ".join(bad[:10])), level="ng")
    after = "ascii" if data.isascii() else a.to
    if a.to == "utf-8" and (a.bom == "add" or (a.bom == "keep" and enc == "utf-8-sig")):
        data, after = BOM + data, "utf-8-sig"
    if data != raw:
        r["new"] = data
        to = []
        if after != enc:
            to.append(LABEL[after] + ("（宣言も）" if redecl else ""))
        elif redecl:
            to.append("宣言を %s に" % DECL[a.to])
        if newline_of(new) != r["nl"]:
            to.append(newline_of(new))
        if not to:
            to.append("末尾に改行")
        r["to"] = "・".join(to)
    return r


def can(c, enc):
    try:
        c.encode(enc)
        return True
    except UnicodeEncodeError:
        return False


def write(p, data, mtime=None):
    """途中で止まっても元のファイルが壊れないよう、別名で書いてから入れ替える"""
    st = p.stat() if p.exists() else None
    fd, tmp = tempfile.mkstemp(prefix=".enctidy-", dir=str(p.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.chmod(tmp, st.st_mode & 0o7777 if st else 0o644)
        if st and hasattr(os, "chown"):
            try:
                os.chown(tmp, st.st_uid, st.st_gid)       # root で動かしても持ち主を変えない
            except OSError:
                pass
        if mtime is not None:
            os.utime(tmp, (mtime, mtime))
        os.replace(tmp, str(p))
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def zipinfo(name, mtime):
    t = dt.datetime.fromtimestamp(max(mtime, 315532800 + 86400))   # ZIP は 1980 年より前の日時を持てない
    zi = zipfile.ZipInfo(name, date_time=t.timetuple()[:6])
    zi.compress_type = zipfile.ZIP_DEFLATED
    zi.external_attr = 0o600 << 16
    return zi


def apply(base, items, a):
    """控えを作ってから書き換える。(控えの ZIP, 書き換えたもの) を返す"""
    ready = []
    for i in items:
        try:
            raw, st = i["file"].read_bytes(), i["file"].stat()
        except OSError as e:
            i.update(new=None, level="ng", note="読めない（%s）" % e.strerror)
            continue
        if sha(raw) != i["sha"]:
            i.update(new=None, level="ng", note="調べている間に変更されたため変えない。もう一度実行してください")
            continue
        ready.append((i, raw, st.st_mtime))
    if not ready:
        return None, []
    z = None
    if not a.no_backup:
        folder = Path(a.backup_dir).expanduser().resolve() if a.backup_dir else base.parent
        folder.mkdir(parents=True, exist_ok=True)
        stem = "enctidy_%s_%s" % (re.sub(r"[^\w.-]", "_", base.name) or "backup", dt.datetime.now().strftime("%Y%m%d-%H%M%S"))
        manifest = {"version": 2, "tool": "enctidy " + __version__, "root": str(base),
                    "created": dt.datetime.now().isoformat(timespec="seconds"),
                    "files": [i["path"] for i, _, _ in ready],
                    "entries": [{"path": i["path"], "before": i["sha"], "after": sha(i["new"]), "mtime": m}
                                for i, _, m in ready]}
        for n in range(1, 1000):
            z = folder / (stem + ("" if n == 1 else "_%d" % n) + ".zip")
            try:
                fd = os.open(str(z), os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
                break
            except FileExistsError:
                continue
        else:
            raise SystemExit("enctidy: 控えの ZIP を作れません: %s" % folder)
        try:
            with os.fdopen(fd, "wb") as fh, zipfile.ZipFile(fh, "w", zipfile.ZIP_DEFLATED) as f:
                f.writestr(zipinfo("enctidy.json", dt.datetime.now().timestamp()),
                           json.dumps(manifest, ensure_ascii=False, indent=1))
                for i, raw, m in ready:
                    f.writestr(zipinfo("files/" + i["path"], m), raw)
            with zipfile.ZipFile(str(z)) as f:              # 控えが読めることを確かめてから書き換える
                if f.testzip():
                    raise zipfile.BadZipFile("壊れています")
        except (OSError, zipfile.BadZipFile) as e:
            if z.exists():
                z.unlink()
            raise SystemExit("enctidy: 控えの作成に失敗しました。何も変えていません（%s）" % e)
    done = []
    for i, _, _ in ready:
        try:
            write(i["file"], i["new"])
            done.append(i)
        except OSError as e:
            i.update(new=None, level="ng", note="書き込めない（%s）" % e.strerror)
    return z, done


def restore(zpath, root, force):
    """控えの ZIP から元に戻す。そろえたあとに手で直したファイルは、--force がなければ戻さない"""
    restored, skipped, same = 0, [], 0
    try:
        with zipfile.ZipFile(zpath) as f:
            info = json.loads(f.read("enctidy.json").decode("utf-8"))
            base = Path(root).resolve() if root else Path(info["root"])
            if not base.is_dir():
                raise SystemExit("enctidy: 戻す先がありません: %s（場所を指定してください）" % base)
            base = base.resolve()
            entries = info.get("entries")
            if entries is None:
                if not force:
                    raise SystemExit("enctidy: 古い形式の控えです。そろえたあとの変更を確かめられないため、"
                                     "--force を付けたときだけ戻します")
                entries = [{"path": x} for x in info["files"]]
            print("戻す先: %s" % safe(str(base)))
            for e in entries:
                rel = e["path"]
                p = (base / rel).resolve()
                if Path(rel).is_absolute() or ".." in Path(rel).parts or base not in p.parents:
                    raise SystemExit("enctidy: 控えの中身が正しくありません: %s" % safe(rel))
                data = f.read("files/" + rel)
                now = p.read_bytes() if p.is_file() else None
                if now is not None and sha(now) == sha(data):
                    same += 1
                    continue
                if not force and e.get("after") and (now is None or sha(now) != e["after"]):
                    skipped.append(rel)
                    continue
                p.parent.mkdir(parents=True, exist_ok=True)
                write(p, data, e.get("mtime"))
                restored += 1
    except (OSError, KeyError, ValueError, zipfile.BadZipFile) as e:
        raise SystemExit("enctidy: 控えを読めません: %s" % e)
    print("[ OK ] %d ファイルを元に戻しました: %s" % (restored, safe(str(base))))
    if same:
        print("[情報] %d ファイルは、すでに元の状態でした" % same)
    for rel in skipped:
        print("[ NG ] %s  そろえたあとに変更されているため戻していません" % safe(rel))
    if skipped:
        print("上書きしてよい場合は --force を付けてください。")
    return 1 if skipped else 0


def width(s):
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in s)


def build_parser():
    ap = argparse.ArgumentParser(prog="enctidy", description="文字コード・改行コード・BOM の混在を見つけて、そろえます",
                                 epilog="終了コード: 0 = そろっている / 1 = 変える必要がある、または変えられなかった / 2 = 指定の間違い")
    ap.add_argument("path", nargs="*", help="フォルダかファイル。複数指定できます（既定: 今のフォルダ）")
    ap.add_argument("--fix", action="store_true", help="実際に書き換える（付けなければ調べるだけ）")
    ap.add_argument("--to", default="utf-8", help="そろえる文字コード: utf-8 / sjis / euc-jp（既定 utf-8）")
    ap.add_argument("--from", dest="src", metavar="ENCODING",
                    help="判定できない・自信がないファイルの文字コードを指定する（sjis / euc-jp / jis / utf-16 など）")
    ap.add_argument("--newline", choices=("lf", "crlf", "keep"), default="lf", help="そろえる改行（既定 lf）")
    ap.add_argument("--bom", choices=("remove", "add", "keep"), default="remove", help="UTF-8 の BOM（既定 remove）")
    ap.add_argument("--final-newline", action="store_true", help="ファイルの最後に改行がなければ足す")
    ap.add_argument("--include", action="append", default=[], metavar="PATTERN",
                    help="対象を絞る（例: *.csv）。普段は変えない種類も対象になる。複数指定できます")
    ap.add_argument("--exclude", action="append", default=[], metavar="PATTERN",
                    help="対象から外す（例: vendor  *.min.js）。複数指定できます")
    ap.add_argument("--git", action="store_true", help="Git が管理しているファイルだけを対象にする（.gitignore を守る）")
    ap.add_argument("--no-default-skip", action="store_true",
                    help="build・dist・node_modules など、いつもは見ないフォルダも見る")
    ap.add_argument("--backup-dir", metavar="DIR", help="控えの ZIP を置く場所（既定: 対象フォルダの1つ上）")
    ap.add_argument("--no-backup", action="store_true", help="控えの ZIP を作らない（Git で戻せるときなど）")
    ap.add_argument("--restore", metavar="ZIP", help="控えから元に戻す。path を付けると、そこへ戻す")
    ap.add_argument("--force", action="store_true", help="--restore で、そろえたあとに変更したファイルも上書きする")
    ap.add_argument("--all", action="store_true", help="変えなくてよいファイルや [確認] もすべて一覧に出す")
    ap.add_argument("--max-mb", type=float, default=20, help="これより大きいファイルは見ない（既定 20）")
    ap.add_argument("--json", action="store_true", help="結果を JSON で出す")
    ap.add_argument("--no-color", action="store_true", help="色を付けない（環境変数 NO_COLOR でも同じ）")
    ap.add_argument("--version", action="version", version="enctidy " + __version__)
    return ap


def main(argv=None):
    ap = build_parser()
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    if a.restore:
        if len(a.path) > 1:
            ap.error("--restore で指定できる戻す先は1つだけです")
        return restore(a.restore, a.path[0] if a.path else None, a.force)
    for k in ("to", "src"):
        v = getattr(a, k)
        if v:
            if v.lower() not in ALIAS:
                ap.error("対応していない文字コードです: " + v)
            setattr(a, k, ALIAS[v.lower()])
    if a.to not in WRITABLE:
        ap.error("--to に指定できるのは utf-8 / sjis / euc-jp です")
    if a.max_mb <= 0:
        ap.error("--max-mb には 0 より大きい数を指定してください")
    paths = []
    for p in a.path or ["."]:
        if not os.path.exists(p):
            print("enctidy: ありません: " + safe(p), file=sys.stderr)
            return 2
        paths.append(Path(p).resolve())
    base = base_of(paths)
    items = [i for i in (plan(p, rel, ex, a) for p, rel, ex in targets(paths, base, a)) if i]
    change = [i for i in items if i["new"] is not None]
    z, done = apply(base, change, a) if a.fix and change else (None, [])
    change = [i for i in items if i["new"] is not None]          # 書き込めなかったものは ng に移っている
    ng = [i for i in items if i["level"] == "ng"]
    code = 1 if ng or (change and not a.fix) else 0
    # [確認] は、ふだんは今回変える（変えた）ファイルだけ。文字コードを扱うプログラム自体では多くなりすぎるため
    hinted = [i for i in items if i["hints"] and i["level"] != "keep" and (a.all or i["new"] is not None)]
    if a.json:
        print(json.dumps({"version": __version__, "ok": not code, "fixed": bool(done), "backup": str(z) if z else None,
                          "files": [{"path": i["path"], "encoding": i["enc"], "newline": i["nl"], "change": i["to"],
                                     "status": "change" if i["new"] is not None else (i["level"] or "ok"),
                                     "note": i["note"], "hints": i["hints"]} for i in items]},
                         ensure_ascii=False, indent=2))
        return code
    color = (sys.stdout.isatty() and not a.no_color and not os.environ.get("NO_COLOR")) or bool(os.environ.get("FORCE_COLOR"))
    if color and os.name == "nt":
        os.system("")                                   # Windows の端末で色を使えるようにする

    def c(s, k):
        return "\033[%sm%s\033[0m" % (k, s) if color else s
    names = ", ".join(safe(p.name or str(p)) for p in paths) if len(paths) > 1 else safe(paths[0].name or str(paths[0]))
    print("%s  %s（%d ファイル）\n" % (c("enctidy", "1"), names, len(items)))
    tally = {}
    for i in items:
        if i["enc"]:
            k = (LABEL.get(i["enc"], i["enc"]), i["nl"])
            tally[k] = tally.get(k, 0) + 1
    for (e, n), k in sorted(tally.items(), key=lambda x: -x[1]):
        print("  %s%s %s %4d  %s" % (e, " " * (14 - width(e)), n + " " * (6 - width(n)), k,
                                     c("■" * max(1, round(30.0 * k / max(tally.values()))), "36")))
    if tally:
        print("")
    w = min(46, max([width(safe(i["path"])) for i in items] or [0]))
    for i in items:
        if i["new"] is not None:
            mark, col = ("[修正]", "32") if a.fix else ("[変更]", "33")
            tail = "%s・%s → %s" % (LABEL.get(i["enc"], i["enc"]), i["nl"], i["to"])
        elif i["level"] == "ng":
            mark, col, tail = "[ NG ]", "31", i["note"]
        elif a.all:
            mark, col = "[そのまま]" if i["level"] else "[ OK ]", "2"
            tail = "%s・%s %s" % (LABEL.get(i["enc"], i["enc"]), i["nl"], i["note"])
        else:
            continue
        path = safe(i["path"])
        print("%s %s%s  %s" % (c(mark, col), path, " " * max(0, w - width(path)), safe(tail)))
    kept = [i for i in items if i["level"] == "keep" and (i["enc"] not in ("ascii", a.to) or i["nl"] not in ("LF", "なし"))]
    if kept and not a.all:
        print("%s %s など %d ファイルは、わざと変えていません。変えるなら --include で指定します"
              % (c("[情報]", "36"), safe(kept[0]["path"]), len(kept)))
    if hinted:
        lines = [(i, h) for i in hinted for h in i["hints"]]
        for i, h in lines if a.all else lines[:8]:
            print("%s %s:%d  %s" % (c("[確認]", "35"), safe(i["path"]), h["line"], safe(h["text"])))
        if len(lines) > 8 and not a.all:
            print("%s ほかに %d か所（--all ですべて表示）" % (c("[確認]", "35"), len(lines) - 8))
        print("       ↑ プログラムの中に %s 以外の文字コードの指定が残っています。必要なら手で直してください" % LABEL[a.to])
    print("")
    if done:
        print(c("%d ファイルをそろえました。" % len(done), "32"))
        if z:
            print("控え: %s\n元に戻すとき: python enctidy.py --restore \"%s\"" % (safe(str(z)), safe(str(z))))
        else:
            print("控えは作っていません（--no-backup）。")
    elif change:
        print(c("%d ファイルを変える必要があります。" % len(change), "33") + " 実際に変えるには --fix を付けてください。")
    elif not ng:
        print(c("すべてそろっています。", "32"))
    if ng:
        print(c("変えられなかったファイルが %d 個あります。" % len(ng), "31"))
    return code


def run():
    """コマンドとして入れたときの入口"""
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n中断しました。", file=sys.stderr)
        sys.exit(130)


if __name__ == "__main__":
    run()
