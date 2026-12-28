---
name: paper-orchestra-thesis
description: >-
  PaperOrchestra-inspired multi-stage academic writing and refinement workflow
  integrated with Antigravity for Science skills (Deep Review, Citation Checker,
  Scientific Literature search) for the Master's thesis LaTeX project under
  docs/修士論文. Use when drafting, revising, plotting experimental results,
  auditing citations, or peer-reviewing chapters of the thesis.
---

# PaperOrchestra × Antigravity for Science 論文執筆スキル

Google Research の **PaperOrchestra**（5段階マルチエージェント論文執筆パイプライン）と、Google DeepMind / **Antigravity for Science** の研究支援スキル群（`deep-review`, `citation-checker`, `literature-search-*`, `paper-processing` 等）を、本リポジトリの修士論文プロジェクト（`docs/修士論文/`）へ統合・適用するための実行手順書です。

## 入力の5要素（Pre-writing Materials）

作業開始前に、以下のプロジェクト資産を起点として確認します。

1. **アイデア・設計メモ（Idea Summary）**: `docs/修士論文/README.md`, `source_notes.md`, 既存ドラフト
2. **実験ログ・生データ（Experimental Logs）**: `docs/修士論文/data/`, `docs/修士論文/追加実験フォルダ/`
3. **LaTeXテンプレート（Template）**: `docs/修士論文/main.tex`, `preamble.tex`, `slab.sty`（`jsbook`, 12pt, A4。テンプレート骨格は変更禁止）
4. **執筆ガイドライン（Guidelines）**: `docs/修士論文/修論の書き方`（IMRAD整合、パラグラフライティング、現在形基本・結論のみ過去形、図表上詰め1ページ最大2点）
5. **既存図表（Figures）**: `docs/修士論文/img/`
6. **任意：PDFレビュー指摘（Paper Review Desktop）**: `rozwer/paper-review-desktop` から書き出した JSON / AI向け依頼文 / 切り抜き画像（人間や指導教員のPDF注釈）

---

## 5段階オーケストレーション手順

### Stage 1: Outline Agent（構成・主張の設計）
1. **1対1対応の検証**: 「課題（第1・2章）＝ 関連研究の比較軸（第4章）＝ 提案の核（第5章）＝ 評価項目（第6章）＝ 結論（第7章）」が過不足なく一致しているか確認する。
2. **主張の純化**: 評価で検証しない一般的なソフトウェア実装工夫（再送・キュー・UI細部など）は研究の主張や比較軸に含めない。
3. **段落設計**: 執筆前に各段落のトピックセンテンス（1段落1主張、What / Why / So What の構造）を確定させる。

### Stage 2 & 3（並列）: Plotting Agent ＋ Literature Agent

#### Stage 2: Plotting Agent（図表生成）
* `docs/修士論文/data/` や追加実験フォルダの一次CSV／ログから、Python（matplotlib等）で論文品質の図表を生成し `docs/修士論文/img/` へ保存する。
* `dvipdfmx` 互換形式（PNG / JPEG / PDF）で出力し、文字サイズ・軸ラベル・単位・分母を明記する。
* LaTeX配置は `[tp]` 上詰め・1ページ合計2点以内、図キャプションは下、表キャプションは上を厳守する。

#### Stage 3: Literature Agent（Antigravity for Science 連携）
* **文献探索**: 不足する先行研究の調査にはインストール済みの `literature-search-openalex` / `literature-search-arxiv` / `paper-finder` スキルを活用する。
* **一次情報の直接照合（ハルシネーション厳禁）**: `docs/修士論文/参考文献/` の原論文PDF（`pdftotext` または `paper-processing` スキル）を直接確認し、先行研究のハードウェア構成・送信内容・数値・結論を正確に記述する。二次要約（他ツールのまとめ等）を裏取りなしに採用しない。
* **引用監査**: 文献追加・大幅改訂時は `citation-checker`（および `citation-check-viewer`）スキルで書誌と本文主張の整合性を検証し、`backmatter/references.tex` の初出順を維持する。

### Stage 4: Section Writing Agent（テンプレート準拠 LaTeX 執筆）
* 文字コードは **UTF-8**、ビルド系は **pLaTeX (`platex`) ＋ `dvipdfmx`** 前提（`pdflatex` / `lualatex` は使用禁止）。
* 時制は概要〜第6章を**現在形**、第7章7.1節（本研究のまとめ）のみ**過去形**で統一する。
* 数値は必ず一次データから転記し、指標の定義（例：全サイクル転送比の削減率 vs バイト削減率、MegaDetector参照再現率 vs 人手正解精度）を厳密に区別する。
* 未測定のデータは捏造せず `\writehere{...}` で明示的に留保する。

### Stage 5: Content Refinement & Verification Agent（査読ループと自動検証）
1. **Paper Review Desktop 連携（PDF指摘の取り込み・反映）**:
   * ユーザーから `paper-review-desktop` 出力（JSON、依頼プロンプト、または図表切り抜き画像）が渡された場合、以下の手順で処理する。
     1. **対象抽出**: 未解決の指摘（コメント・引用テキスト・ページ番号・切り抜き画像）を抽出し、「良い点」や解決済み項目は変更対象から除外する。
     2. **ソース特定**: 引用テキストとページ位置から `docs/修士論文/` 配下の該当 `.tex` ファイルおよび行範囲を特定する。
     3. **連動チェック付き修正**: 指摘箇所を修正する際、概要・序論・結論との数値・主張の整合性、時制ルール（第7章7.1節のみ過去形）、参考文献の初出順を崩さないよう確認する。根拠確認が必要な場合は必ず `docs/修士論文/参考文献/` の一次情報を照合する。
     4. **対応レポート返却**: 各指摘ID／引用箇所ごとに「変更ファイル・修正内容・確認が必要な残件」を構造化して返し、アプリ側でのステータス更新や再取り込みを容易にする。
2. **多角的査読（Deep Review 連携）**:
   * 大学教授視点で IMRAD の論理接続、主張の飛躍、先行研究との差異の正確性、表現の客観性を点検する。
   * Deep Review のエクスポートフォルダやレビューコメントがある場合は、インストール済みの `deep-review` スキルに従ってトリアージ・引用修復・安全な改訂を行う。
3. **引用順・残存チェック＆ビルド検証**:
   * 以下の検証スクリプトを実行し、参考文献の網羅性・初出順一致・警告0件を確認する。
     ```powershell
     powershell -NoProfile -ExecutionPolicy Bypass -File ".agents\skills\paper-orchestra-thesis\scripts\verify_thesis.ps1"
     ```
   * PDF を再生成する場合は `-Build` を付けて実行する（環境により `platex` が外部の TeX Live 設定を読むため必要に応じてサンドボックス外で実行）。
     ```powershell
     powershell -NoProfile -ExecutionPolicy Bypass -File ".agents\skills\paper-orchestra-thesis\scripts\verify_thesis.ps1" -Build
     ```
   * `docs/修士論文/out/bthesis/compile-pass-3.txt` に `Warning` / `Undefined` / `Overfull` が **0件** であることを完了基準とする。
