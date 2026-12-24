# 開発に参加するには

不具合の報告、要望、プルリクエストを歓迎します。

## 不具合の報告

[Issues](https://github.com/monou-jp/enctidy/issues) から報告してください。次の情報があると助かります。

- `python3 enctidy.py --version` と `python3 --version` の結果
- OS（Windows / macOS / Linux）
- 実行したコマンドと、表示された結果（`--no-color` を付けるとコピーしやすくなります）
- 再現できる小さなファイル（できれば。社外秘の内容は含めないでください）

セキュリティに関わる問題は Issues に書かず、[SECURITY.md](SECURITY.md) の方法で知らせてください。

## 開発の方針

- **1ファイル・標準ライブラリだけ**: `enctidy.py` をコピーするだけで使えることを大切にしています。外部のライブラリは追加しません。
- **Python 3.8 以上で動くこと**: 新しい文法（`match` 文、`:=` など）は使いません。
- **壊さないことを最優先**: 判定に自信がないときは変えずに知らせます。迷ったら「変えない」側に倒してください。
- **表示は日本語で、短く**: 利用者は文字コードに詳しくない人も想定しています。

## 手元で試す

```sh
git clone https://github.com/monou-jp/enctidy
cd enctidy
python -m unittest discover -s tests -v
```

テストは標準の `unittest` だけで動きます。機能の追加や修正には、テストも合わせて追加してください。

## プルリクエスト

1. `main` から作業用のブランチを作る
2. 変更とテストを追加し、`python -m unittest discover -s tests` が通ることを確かめる
3. 利用者に見える変更なら、`CHANGELOG.md` の先頭に追記する
4. 必要に応じて `README.md` と `docs/index.html` も直す

## リリースの手順（管理者向け）

1. `enctidy.py` の `__version__` と `pyproject.toml` の `version` を上げる（テストで一致を確かめています）
2. `CHANGELOG.md` に日付とバージョンを書く
3. `git tag vX.Y.Z` してプッシュし、GitHub の Releases を作る
