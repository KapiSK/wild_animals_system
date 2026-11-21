# 現行英語原稿に準拠する日本語訳版

作成日：2026年10月26日

- `main_japanese.pdf`：日本語訳PDF。
- `main_japanese.tex`：日本語訳のLaTeX原稿。LuaLaTeXで組版する。
- `translation_ja.json`：作成時の段落・見出し・表記の翻訳対応データ。
- 翻訳元：同じディレクトリの `main_english.tex`。

タイトル、概要、キーワード、本文、節見出し、図表キャプション、表内の項目、謝辞を翻訳した。数値、式、引用順序、図表の参照先は英語版に合わせた。英語版で区別している測定と推定、参照ラベルと人手による正解ラベル、PIRの動体検知とAIの動物検出、画像と撮影イベント、今後の検討事項も維持している。

著者名・所属・連絡先、参考文献の書誌情報、図の画像自体（画像内の英語を含む）は英語版を保持した。図4の小見出しとキャプションは日本語訳している。日本語訳の作成に伴って英語版の内容やPDFは変更していない。

日本語訳は内容確認用であり、英語原稿と改ページ位置が一致することは保証しない。翻訳元の記述に対する新たな訂正や事実の補足は行っていない。

再ビルドはこのディレクトリで以下を実行する。

```powershell
lualatex -interaction=nonstopmode -halt-on-error main_japanese.tex
bibtex main_japanese
lualatex -interaction=nonstopmode -halt-on-error main_japanese.tex
lualatex -interaction=nonstopmode -halt-on-error main_japanese.tex
```

LuaLaTeXのフォントキャッシュに書き込めない環境では、事前に次を実行する。

```powershell
$translationCache = Join-Path $env:TEMP 'icoiact_luatex_cache'
New-Item -ItemType Directory -Path $translationCache -Force | Out-Null
$env:TEXMFCACHE = $translationCache
$env:TEXMFVAR = $translationCache
```
