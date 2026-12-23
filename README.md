# enctidy

> 文字コード・改行コード・BOM の混在を見つけて、そろえるツール

[![License: BSD 3-Clause](https://img.shields.io/badge/License-BSD%203--Clause-blue.svg)](LICENSE) ![Python 3.7+](https://img.shields.io/badge/Python-3.7%2B-blue.svg) ![依存なし](https://img.shields.io/badge/dependencies-none-green.svg) ![1ファイル](https://img.shields.io/badge/single--file-yes-green.svg)

昔から引き継いだフォルダには、Shift_JIS と UTF-8、CRLF と LF が混ざっています。enctidy は、フォルダ全体の状態を一覧にし、まとめてそろえます。変える前の状態は ZIP に残るので、いつでも戻せます。

![フォルダの状態を調べる](docs/img/scan.png)

画像つきのマニュアル: [https://monou-jp.github.io/enctidy/](https://monou-jp.github.io/enctidy/)

## こんなときに

- 引き継いだサイトやシステムの文字コードを、UTF-8 にそろえたい
- Windows で編集したファイルを、サーバに上げる前に直したい
- Git の差分が、改行の違いだけで埋まってしまう
- どのファイルが文字化けの原因か調べたい

## 使い方の流れ

![使い方の流れ](docs/img/flow.svg)

## 用意するもの

- Python 3.7 以上
- `enctidy.py` の1ファイルだけ（追加のライブラリは不要）

```
curl -O https://raw.githubusercontent.com/monou-jp/enctidy/main/enctidy.py
```

コマンドとして入れることもできます。入れたあとは `enctidy` だけで呼び出せます。

```
python -m pip install git+https://github.com/monou-jp/enctidy
```

## 機能

| 機能 | 内容 |
|---|---|
| 全体を一覧に | 文字コードと改行の組み合わせごとに、数を表示 |
| 判定 | UTF-8 / BOM付 / Shift_JIS / EUC-JP / JIS / UTF-16 |
| 宣言も直す | `<meta charset>`、@charset、# coding:、XML 宣言を変換後に合わせる |
| 壊さない | 判定に自信がないとき、表せない文字があるときは変えずに知らせる |
| 変えないほうがよいもの | .bat・.ps1・.csv などは、指定しない限り触らない |
| 控えと復元 | 変更前のファイルを ZIP に残し、1コマンドで戻せる |

## コマンド

| コマンド | 内容 |
|---|---|
| `python3 enctidy.py` | 今のフォルダを調べる |
| `python3 enctidy.py --fix` | UTF-8（BOMなし）・LF にそろえる |
| `python3 enctidy.py site --fix --exclude "vendor/*"` | 場所と除外を指定する |
| `python3 enctidy.py --include "*.csv" --bom add --newline crlf --fix` | CSV を Excel で開ける形にする |
| `python3 enctidy.py old.txt --from sjis --fix` | 判定できないファイルを、指定して変換する |
| `python3 enctidy.py --restore enctidy_site_20261223-101500.zip` | 元に戻す |

すべての指定は `python enctidy.py --help` で確認できます。

## 画面の例

### そろえる

![そろえる](docs/img/fix.png)

### 元に戻す

![元に戻す](docs/img/restore.png)

## 注意点

- 短い日本語だけのファイルでは、Shift_JIS と EUC-JP を取り違えることがあります。自信がないものは変えませんが、結果は目で確認してください。
- プログラムの中で文字コードを指定して読み書きしている場合（open(..., encoding="cp932") など）は、そのコードも直す必要があります。
- サーバの設定（.htaccess の AddDefaultCharset など）は変えません。
- .git や node_modules、venv の中は対象外です。
- 控えの ZIP は、対象フォルダの1つ上に作ります。Web で公開されるフォルダの中にできる場合は、--backup-dir で場所を変えてください。

## 終了コード

0 = そろっている / 1 = 変える必要がある、または変えられなかった / 2 = 指定の間違い

## テスト

```
python -m unittest discover -s tests
```

## ライセンス

[BSD 3-Clause License](LICENSE)

制作: [門王](https://monou.jp)
