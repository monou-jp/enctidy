# enctidy

> 文字コード・改行コード・BOM の混在を見つけて、まとめてそろえるツール

[![test](https://github.com/monou-jp/enctidy/actions/workflows/test.yml/badge.svg)](https://github.com/monou-jp/enctidy/actions/workflows/test.yml)
[![License: BSD 3-Clause](https://img.shields.io/badge/License-BSD%203--Clause-blue.svg)](LICENSE)
![Python 3.8+](https://img.shields.io/badge/Python-3.8%2B-blue.svg)
![依存なし](https://img.shields.io/badge/dependencies-none-green.svg)
![1ファイル](https://img.shields.io/badge/single--file-yes-green.svg)

昔から引き継いだフォルダには、Shift_JIS と UTF-8、CRLF と LF が混ざっています。enctidy はフォルダ全体の状態を一覧にし、1つのコマンドでそろえます。変える前の状態は ZIP に残るので、いつでも戻せます。

![フォルダの状態を調べる](docs/img/scan.png)

**画像つきのマニュアル: <https://monou-jp.github.io/enctidy/>**

## こんなときに

- 引き継いだサイトやシステムの文字コードを、UTF-8 にそろえたい
- Windows で編集したファイルの CRLF や BOM を、サーバに上げる前に直したい
- Git の差分が、改行の違いだけで埋まってしまう
- どのファイルが文字化けの原因か調べたい（中身は UTF-8 なのに `<meta charset="Shift_JIS">` のまま、など）
- CI や pre-commit で、Shift_JIS や CRLF のファイルが入るのを防ぎたい

## インストール

必要なのは **Python 3.8 以上**だけです（追加のライブラリは不要）。

**方法1: ファイルを1つ置くだけ**

```sh
curl -O https://raw.githubusercontent.com/monou-jp/enctidy/main/enctidy.py
python3 enctidy.py --version
```

**方法2: コマンドとして入れる**

```sh
python3 -m pip install git+https://github.com/monou-jp/enctidy
enctidy --version
```

Windows では `python3` の代わりに `python` または `py` を使ってください。

## 使い方

![使い方の流れ](docs/img/flow.svg)

```sh
cd 対象のフォルダ
python3 enctidy.py            # 1. 調べる（何も変えない）
python3 enctidy.py --fix      # 2. UTF-8（BOMなし）・LF にそろえる。控えの ZIP を自動で作る
python3 enctidy.py --restore enctidy_site_20261224-101500.zip   # 3. 元に戻す
```

| 表示 | 意味 |
|---|---|
| `[変更]` / `[修正]` | 変える予定 / 変えた |
| `[ NG ]` | 自動では変えられない（判定に自信がない・表せない文字があるなど） |
| `[情報]` | .bat や .csv など、わざと変えていないもの |
| `[確認]` | 今回変えるファイルの中に、古い文字コードの指定（`mb_internal_encoding('SJIS')` など）が残っている行。`--all` ですべてのファイルについて表示 |

### そろえる

![そろえる](docs/img/fix.png)

### 元に戻す

そろえたあとに手で直したファイルは上書きしません（上書きするときは `--force`）。

![元に戻す](docs/img/restore.png)

## 機能

| 機能 | 内容 |
|---|---|
| 全体を一覧に | 文字コードと改行の組み合わせごとに、数を表示 |
| 判定 | ASCII / UTF-8 / UTF-8 BOM付 / Shift_JIS（CP932）/ EUC-JP / JIS / UTF-16 |
| そろえる | 文字コード（UTF-8・Shift_JIS・EUC-JP）、改行（LF・CRLF）、BOM、末尾の改行 |
| 宣言も直す | `<meta charset>`、`@charset`、`# coding:`、XML 宣言を中身に合わせる。中身と宣言の食い違いも直す |
| 残った指定を知らせる | `SJIS` や `EUC-JP` を指定しているコードの行を `[確認]` で表示 |
| 壊さない | 判定に自信がないとき、表せない文字があるときは変えずに知らせる |
| 変えないほうがよいもの | .bat・.cmd・.ps1・.vbs・.csv・.tsv・.log は、指定しない限り触らない |
| 控えと復元 | 変更前のファイルを ZIP に残し、1コマンドで戻せる（日時も元どおり） |
| 対象を選ぶ | 複数のパス、`--include` / `--exclude`、`--git`（.gitignore を守る） |
| 自動化 | 終了コード、`--json`、pre-commit フック、GitHub Actions |

## よく使う例

| やりたいこと | コマンド |
|---|---|
| 場所を指定し、vendor を除いてそろえる | `python3 enctidy.py site --fix --exclude vendor` |
| Git 管理下のファイルだけ、控えなしでそろえる | `python3 enctidy.py --git --fix --no-backup` |
| CSV を Excel で開ける形にする | `python3 enctidy.py --include "*.csv" --bom add --newline crlf --fix` |
| 判定できないファイルを、指定して変換する | `python3 enctidy.py old.txt --from sjis --fix` |
| Shift_JIS・CRLF にそろえる | `python3 enctidy.py --to sjis --newline crlf --fix` |
| 控えを公開フォルダの外に置く | `python3 enctidy.py public_html --fix --backup-dir ~/backup` |
| 結果を JSON で出す | `python3 enctidy.py --json > report.json` |

すべての指定は `python3 enctidy.py --help`、または[マニュアルのオプション一覧](https://monou-jp.github.io/enctidy/#opts)で確認できます。

## CI・pre-commit

**GitHub Actions**（そろっていないファイルがあると失敗します）

```yaml
- uses: actions/checkout@v4
- uses: actions/setup-python@v5
  with:
    python-version: "3.x"
- run: |
    curl -sSO https://raw.githubusercontent.com/monou-jp/enctidy/main/enctidy.py
    python enctidy.py --git --no-color
```

**pre-commit**（`.pre-commit-config.yaml`）

```yaml
repos:
  - repo: https://github.com/monou-jp/enctidy
    rev: v1.1.0
    hooks:
      - id: enctidy          # コミット前にそろえる（控えは作らない）
      # - id: enctidy-check  # 調べるだけ
```

## 終了コード

| コード | 意味 |
|---|---|
| 0 | そろっている（`--fix` のときは、すべてそろえられた） |
| 1 | 変える必要がある、または変えられなかったファイルがある |
| 2 | 指定の間違い |

## 注意点

- 短い日本語だけのファイルでは、Shift_JIS と EUC-JP を取り違えることがあります。自信がないものは変えませんが、結果は目で確認してください。
- プログラムの中で文字コードを指定して読み書きしている場合（`open(..., encoding="cp932")` など）は、そのコードも直す必要があります。`[確認]` を参考にしてください。
- サーバの設定（`.htaccess` の `AddDefaultCharset` など）やデータベースの文字コードは変えません。
- `.git`・`node_modules`・`venv`・`build`・`dist` などの中は対象外です（`--no-default-skip` で対象にできます）。シンボリックリンクはたどりません。
- 控えの ZIP は対象フォルダの1つ上に作ります。Web で公開されるフォルダの中にできる場合は `--backup-dir` で場所を変えてください。控えには元のファイルがそのまま入っています。

## 開発

```sh
git clone https://github.com/monou-jp/enctidy
cd enctidy
python -m unittest discover -s tests -v
```

詳しくは [CONTRIBUTING.md](CONTRIBUTING.md) を、変更の履歴は [CHANGELOG.md](CHANGELOG.md) を見てください。セキュリティ上の問題は [SECURITY.md](SECURITY.md) の方法で知らせてください。

## ライセンス

[BSD 3-Clause License](LICENSE)

制作: [門王](https://monou.jp) ／ マニュアルの写真: [Viktor Talashuk](https://unsplash.com/photos/05HLFQu8bFw)（Unsplash）
