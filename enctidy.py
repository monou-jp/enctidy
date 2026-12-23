#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""enctidy - 文字コード・改行コード・BOM の混在を見つけて、そろえるツール

使い方:
    python3 enctidy.py                      今のフォルダの状態を一覧にする（何も変えない）
    python3 enctidy.py --fix                UTF-8（BOMなし）・LF にそろえる（控えを ZIP に残す）
    python3 enctidy.py --restore 控え.zip    そろえる前に戻す
"""
import argparse
import datetime as dt
import fnmatch
import json
import os
import re
import sys
import tempfile
import zipfile
from pathlib import Path

__version__ = "1.0.0"
SKIP_DIRS = {".git", ".hg", ".svn", ".idea", ".vscode", "node_modules", "venv", ".venv", "__pycache__", ".tox", "dist", "build", "site-packages", ".mypy_cache", ".pytest_cache"}
TEXT = {".py", ".pyw", ".cgi", ".pl", ".pm", ".php", ".rb", ".js", ".mjs", ".ts", ".jsx", ".tsx", ".vue", ".css", ".scss", ".html", ".htm", ".xhtml", ".xml", ".svg", ".json", ".yml", ".yaml", ".toml", ".ini", ".cfg", ".conf",
        ".md", ".rst", ".txt", ".sql", ".sh", ".tpl", ".j2", ".jinja", ".java", ".c", ".h", ".cpp", ".cs", ".go", ".rs", ".vb", ".csv", ".tsv", ".bat", ".cmd", ".ps1", ".vbs", ".htaccess", ".gitignore", ".gitattributes", ".editorconfig", ".log"}
NAMES = {".htaccess", ".gitignore", ".gitattributes", ".editorconfig", "makefile", "dockerfile", "license", "readme", "requirements.txt"}
# 文字コードや改行を変えると動かなくなることがあるもの。--include で明示されたときだけ変える
KEEP = {".bat": "コマンドプロンプト用（Shift_JIS・CRLF が必要なことがある）", ".cmd": "コマンドプロンプト用（Shift_JIS・CRLF が必要なことがある）", ".ps1": "PowerShell 用（BOM が必要なことがある）", ".vbs": "VBScript 用（Shift_JIS が必要）",
        ".csv": "データ（Excel や取り込み先の都合がある）", ".tsv": "データ（取り込み先の都合がある）", ".log": "記録"}
LABEL = {"ascii": "ASCII", "utf-8": "UTF-8", "utf-8-sig": "UTF-8 BOM付", "cp932": "Shift_JIS", "euc_jp": "EUC-JP", "iso2022_jp": "JIS", "utf-16": "UTF-16"}
ALIAS = {"utf8": "utf-8", "utf-8": "utf-8", "sjis": "cp932", "shift_jis": "cp932", "shift-jis": "cp932", "cp932": "cp932", "euc": "euc_jp", "euc-jp": "euc_jp", "euc_jp": "euc_jp"}
DECL = {"utf-8": "utf-8", "cp932": "Shift_JIS", "euc_jp": "EUC-JP"}
PY_DECL = {"utf-8": "utf-8", "cp932": "cp932", "euc_jp": "euc_jp"}


def score(s):
    """日本語として自然な文字の割合。読み違えると、半角カナや珍しい漢字が増える"""
    x = [c for c in s if ord(c) > 0x7F]
    if not x:
        return 1.0
    good = sum("\u3040" <= c <= "\u30ff" or c in "、。・「」ー（）！？" for c in x)
    bad = sum("\uff61" <= c <= "\uff9f" or "\ue000" <= c <= "\uf8ff" for c in x)
    return (good - 2 * bad) / len(x)


def detect(raw):
    """(文字コード, 本文, 確か) を返す。文字ファイルでなければ None"""
    if raw.startswith(b"\xef\xbb\xbf"):
        try:
            return "utf-8-sig", raw.decode("utf-8-sig"), True
        except UnicodeDecodeError:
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
    """ファイルの中に書かれた文字コードの宣言を、変換後に合わせる"""
    n, s = DECL[enc], suffix.lower()
    if s in (".py", ".pyw", ".cgi"):
        lines = text.split("\n", 2)
        for i in range(min(2, len(lines))):
            if re.match(r"^[ \t\f]*#.*?coding[:=]", lines[i]):
                lines[i] = re.sub(r"(coding[:=][ \t]*)[-\w.]+", lambda m: m.group(1) + PY_DECL[enc], lines[i], count=1)
                break
        text = "\n".join(lines)
    if s in (".html", ".htm", ".xhtml", ".php", ".tpl", ".j2", ".jinja", ".cgi", ".vue"):
        text = re.sub(r"(?i)(<meta\b[^>]*?charset\s*=\s*[\"']?)[-\w]+", lambda m: m.group(1) + n, text)
    if s in (".xml", ".xhtml", ".svg", ".html", ".htm"):
        text = re.sub(r"(?i)^(\ufeff?\s*<\?xml\b[^>]*?encoding\s*=\s*[\"'])[-\w]+", lambda m: m.group(1) + n, text)
    if s in (".css", ".scss"):
        text = re.sub(r"(?i)^(\s*@charset\s+[\"'])[-\w]+", lambda m: m.group(1) + n, text)
    return text


def targets(root, a):
    root = Path(root)
    if root.is_file():
        yield root, root.name
        return
    for d, ds, fs in os.walk(str(root)):
        ds[:] = sorted(x for x in ds if x not in SKIP_DIRS)
        for f in sorted(fs):
            p = Path(d) / f
            rel = p.relative_to(root).as_posix()
            if p.is_symlink() or any(fnmatch.fnmatch(rel, g) or fnmatch.fnmatch(f, g) for g in a.exclude):
                continue
            named = any(fnmatch.fnmatch(rel, g) or fnmatch.fnmatch(f, g) for g in a.include)
            if a.include and not named:
                continue
            if named or p.suffix.lower() in TEXT or f.lower() in NAMES:
                yield p, rel


def plan(p, rel, a):
    """1ファイルを調べ、変えるなら変換後のバイト列も用意する"""
    r = {"path": rel, "file": p, "enc": "", "nl": "", "new": None, "note": "", "level": "", "to": ""}
    try:
        if p.stat().st_size > a.max_mb * 1048576:
            return dict(r, note="大きすぎるため対象外", level="skip")
        raw = p.read_bytes()
    except OSError as e:
        return dict(r, note="読めない（%s）" % e.strerror, level="ng")
    if not raw:
        return None
    if a.src:
        try:
            got = (a.src, raw.decode(a.src), True)
        except UnicodeDecodeError:
            return dict(r, note="%s として読めない" % LABEL.get(a.src, a.src), level="ng")
    else:
        got = detect(raw)
    if not got:
        if b"\0" in raw[:4096]:
            return None
        return dict(r, enc="不明", note="文字コードを判定できない", level="ng")
    enc, text, sure = got
    r.update(enc=enc, nl=newline_of(text))
    explicit = any(fnmatch.fnmatch(rel, g) or fnmatch.fnmatch(p.name, g) for g in a.include) or Path(a.path).is_file()
    if p.suffix.lower() in KEEP and not explicit:
        return dict(r, note="変えない: " + KEEP[p.suffix.lower()], level="keep")
    if not sure:
        return dict(r, note="判定に自信がないため変えない。--from で文字コードを指定する", level="ng")
    new = text
    if a.newline != "keep":
        new = re.sub(r"\r\n|\r|\n", "\n", new)
    if enc not in ("ascii", a.to, "utf-8-sig" if a.to == "utf-8" else a.to):
        new = redeclare(new, a.to, p.suffix)
    if a.final_newline and new and not new.endswith(("\n", "\r")):
        new += "\n"
    if a.newline == "crlf":
        new = new.replace("\n", "\r\n")
    try:
        data = new.encode(a.to)
    except UnicodeEncodeError as e:
        bad = sorted({c for c in new if not can(c, a.to)})
        return dict(r, note="%s で表せない文字があるため変えない: %s" % (LABEL[a.to], " ".join(bad[:10])), level="ng")
    if a.to == "utf-8" and (a.bom == "add" or (a.bom == "keep" and enc == "utf-8-sig")):
        data = b"\xef\xbb\xbf" + data
    if data != raw:
        r["new"] = data
        to = []
        after = detect(data)[0]
        if after != enc:
            to.append(LABEL[after])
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


def write(p, data):
    """途中で止まっても元のファイルが壊れないよう、別名で書いてから入れ替える"""
    fd, tmp = tempfile.mkstemp(prefix=".enctidy-", dir=str(p.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.chmod(tmp, p.stat().st_mode & 0o7777 if p.exists() else 0o644)
        os.replace(tmp, str(p))
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def apply(root, items, folder):
    root = Path(root).resolve()
    base = root if root.is_dir() else root.parent
    folder = Path(folder).expanduser() if folder else base.parent
    folder.mkdir(parents=True, exist_ok=True)
    z = folder / ("enctidy_%s_%s.zip" % (re.sub(r"[^\w.-]", "_", base.name) or "backup", dt.datetime.now().strftime("%Y%m%d-%H%M%S")))
    n = 1
    while z.exists():
        n += 1
        z = z.with_name(re.sub(r"(_\d+)?\.zip$", "_%d.zip" % n, z.name))
    with zipfile.ZipFile(str(z), "w", zipfile.ZIP_DEFLATED) as f:
        f.writestr("enctidy.json", json.dumps({"root": str(base), "files": [i["path"] for i in items]}, ensure_ascii=False))
        for i in items:
            f.write(str(i["file"]), "files/" + i["path"])
    with zipfile.ZipFile(str(z)) as f:                 # 控えが読めることを確かめてから書き換える
        if f.testzip():
            raise SystemExit("enctidy: 控えの作成に失敗しました。何も変えていません")
    for i in items:
        write(i["file"], i["new"])
    return z


def restore(z, root):
    try:
        with zipfile.ZipFile(z) as f:
            info = json.loads(f.read("enctidy.json").decode("utf-8"))
            base = Path(root).resolve() if root else Path(info["root"])
            if not base.is_dir():
                raise SystemExit("enctidy: 戻す先がありません: %s（場所を指定してください）" % base)
            for rel in info["files"]:
                p = (base / rel).resolve()
                if base.resolve() not in p.parents:
                    raise SystemExit("enctidy: 控えの中身が正しくありません")
                p.parent.mkdir(parents=True, exist_ok=True)
                write(p, f.read("files/" + rel))
    except (OSError, KeyError, ValueError, zipfile.BadZipFile) as e:
        raise SystemExit("enctidy: 控えを読めません: %s" % e)
    print("[ OK ] %d ファイルを元に戻しました: %s" % (len(info["files"]), base))
    return 0


def width(s):
    import unicodedata
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in s)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="enctidy", description="文字コード・改行コード・BOM の混在を見つけて、そろえます")
    ap.add_argument("path", nargs="?", default=None, help="フォルダかファイル（既定: 今のフォルダ）")
    ap.add_argument("--fix", action="store_true", help="実際に書き換える（付けなければ調べるだけ）")
    ap.add_argument("--to", default="utf-8", help="そろえる文字コード: utf-8 / sjis / euc-jp（既定 utf-8）")
    ap.add_argument("--from", dest="src", help="元の文字コードを決め打ちする（判定できないとき）")
    ap.add_argument("--newline", choices=("lf", "crlf", "keep"), default="lf", help="そろえる改行（既定 lf）")
    ap.add_argument("--bom", choices=("remove", "add", "keep"), default="remove", help="UTF-8 の BOM（既定 remove）")
    ap.add_argument("--final-newline", action="store_true", help="ファイルの最後に改行がなければ足す")
    ap.add_argument("--include", action="append", default=[], metavar="PATTERN", help="対象を絞る（例: *.csv）。普段は変えない種類も対象になる")
    ap.add_argument("--exclude", action="append", default=[], metavar="PATTERN", help="対象から外す")
    ap.add_argument("--backup-dir", metavar="DIR", help="控えの ZIP を置く場所（既定: 対象フォルダの1つ上）")
    ap.add_argument("--restore", metavar="ZIP", help="控えから元に戻す")
    ap.add_argument("--all", action="store_true", help="変えなくてよいファイルも一覧に出す")
    ap.add_argument("--max-mb", type=float, default=20, help="これより大きいファイルは見ない（既定 20）")
    ap.add_argument("--json", action="store_true", help="結果を JSON で出す")
    ap.add_argument("--no-color", action="store_true")
    ap.add_argument("--version", action="version", version="enctidy " + __version__)
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    if a.restore:
        return restore(a.restore, a.path)
    a.path = a.path or "."
    for k in ("to", "src"):
        v = getattr(a, k)
        if v:
            if v.lower() not in ALIAS:
                ap.error("対応していない文字コードです: " + v)
            setattr(a, k, ALIAS[v.lower()])
    if not os.path.exists(a.path):
        print("enctidy: ありません: " + a.path, file=sys.stderr)
        return 2
    items = [i for i in (plan(p, rel, a) for p, rel in targets(a.path, a)) if i]
    change, ng = [i for i in items if i["new"] is not None], [i for i in items if i["level"] == "ng"]
    z = apply(a.path, change, a.backup_dir) if a.fix and change else None
    code = 1 if ng or (change and not a.fix) else 0
    if a.json:
        print(json.dumps({"ok": not code, "fixed": bool(z), "backup": str(z) if z else None, "files": [{"path": i["path"], "encoding": i["enc"], "newline": i["nl"], "change": i["to"], "note": i["note"]} for i in items]}, ensure_ascii=False, indent=2))
        return code
    if os.name == "nt":
        os.system("")
    color = (sys.stdout.isatty() and not a.no_color and not os.environ.get("NO_COLOR")) or bool(os.environ.get("FORCE_COLOR"))
    c = lambda s, k: "\033[%sm%s\033[0m" % (k, s) if color else s
    print("%s  %s（%d ファイル）\n" % (c("enctidy", "1"), Path(a.path).resolve().name, len(items)))
    tally = {}
    for i in items:
        if i["enc"]:
            k = (LABEL.get(i["enc"], i["enc"]), i["nl"])
            tally[k] = tally.get(k, 0) + 1
    for (e, n), k in sorted(tally.items(), key=lambda x: -x[1]):
        print("  %s%s %s %4d  %s" % (e, " " * (14 - width(e)), n + " " * (6 - width(n)), k, c("■" * max(1, round(30.0 * k / max(tally.values()))), "36")))
    print("")
    w = min(46, max([width(i["path"]) for i in items] or [0]))
    for i in items:
        if i["new"] is not None:
            mark, col, tail = ("[修正]", "32", "") if a.fix else ("[変更]", "33", "")
            tail = "%s・%s → %s" % (LABEL.get(i["enc"], i["enc"]), i["nl"], i["to"])
        elif i["level"] == "ng":
            mark, col, tail = "[ NG ]", "31", i["note"]
        elif a.all:
            mark, col, tail = "[そのまま]" if i["level"] else "[ OK ]", "2", "%s・%s %s" % (LABEL.get(i["enc"], i["enc"]), i["nl"], i["note"])
        else:
            continue
        print("%s %s%s  %s" % (c(mark, col), i["path"], " " * max(0, w - width(i["path"])), tail))
    kept = [i for i in items if i["level"] == "keep" and (i["enc"] not in ("ascii", a.to) or i["nl"] not in ("LF", "なし"))]
    if kept and not a.all:
        print("[情報] %s など %d ファイルは、わざと変えていません。変えるなら --include で指定します" % (kept[0]["path"], len(kept)))
    print("")
    if z:
        print(c("%d ファイルをそろえました。" % len(change), "32") + "\n控え: %s\n元に戻すとき: python enctidy.py --restore \"%s\"" % (z, z))
    elif change:
        print(c("%d ファイルを変える必要があります。" % len(change), "33") + " 実際に変えるには --fix を付けてください。")
    elif not ng:
        print(c("すべてそろっています。", "32"))
    if ng:
        print(c("変えられなかったファイルが %d 個あります。" % len(ng), "31"))
    return code


if __name__ == "__main__":
    sys.exit(main())
