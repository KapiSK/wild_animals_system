---
name: ja-academic-proofread
description: >-
  Japanese academic prose, context, and style proofreading skill for LaTeX
  theses (inspired by yomiyasu, meiseki, and textlint technical-writing rules).
  Combines a Python static linter for LaTeX Japanese sentences with contextual
  review of topic sentences, subject-predicate agreement, tense consistency,
  and natural academic Japanese without altering technical meaning.
---

# 日本語学術論文・文脈校正スキル（`ja-academic-proofread`）

日本語の修士論文・学会論文（`.tex`）を対象に、**静的リンターによる機械的な網羅チェック**と**文脈・統語レベルの意味解釈を伴う推敲**を組み合わせて文章品質を高めるスキルです。

## 設計原則
1. **意味を変えない（`meiseki` 原則）**：推敲時に技術的な主張・数値・限定条件（「〜を参照とする」「〜の条件下で」等）を勝手に弱めたり誇張したりしない。
2. **構造から直す（`yomiyasu` 原則）**：単語の言い換えだけで済ませず、長い複文や「誰が・何を・どうしたか」が曖昧な文は主語と述語を近づけて分割・再構成する。
3. **機械チェックと文脈チェックの役割分担（`textlint` 併用原則）**：形式的な問題（長文・表記ゆれ・時制・助詞連続・文末連続）はスクリプトで網羅検出し、AIは文脈接続・論理飛躍・指示語の曖昧さに集中する。

---

## 実行手順

### Step 1: 静的リンターの実行
まず同梱の Python リンターを走らせ、対象 `.tex` ファイルの形式的な問題点を一覧化する。

```powershell
python ".agents\skills\ja-academic-proofread\scripts\ja_lint.py"
```

検査項目：
- **長文検出**：1文が100文字を超える文（複文の分割候補）
- **読点過多**：1文中の読点（`，` / `、`）が5個以上
- **助詞「の」連続**：`の` が3回以上連続する名詞句
- **接続助詞「が，」重複**：1文内に `が，` が2回以上出現
- **文末表現の連続**：同一文末（`である．` / `する．` / `となる．` 等）が3文以上連続
- **表記ゆれ**：`サーバ/サーバー`, `センサ/センサー`, `ルータ/ルーター`, `インタフェース/インターフェース`, `トレイルカメラ/センサカメラ` 等の混在
- **主観・AI臭表現**：`非常に`, `とても`, `画期的`, `シームレス`, `〜と思われる`, `〜と考えられる` 等
- **時制チェック**：概要〜第6章での過去形（`した．` / `であった．` / `となった．`）混入、および第7章7.1節（本研究のまとめ）での現在形混入

### Step 2: 文脈・パラグラフ監査（LLM推敲）
Step 1 の検出結果に加え、各段落を以下の5観点で点検する。
1. **主語と述語の対応**：主語が省略されすぎていないか、長い修飾節のせいで主語と述語がねじれていないか。
2. **1段落1主張（トピックセンテンス）**：段落冒頭の一文だけで論理展開（A→B→C）が追えるか。
3. **段落・文の接続と指示語**：「これ」「その」「一方」「また」が指す対象が直前の文脈から一意に定まるか。
4. **論文としての客観性・簡潔性**：冗長な前置きや重複表現を削ぎ、定量的な根拠に即した表現になっているか。
5. **他スキルとの複合検証**：修正後は `paper-orchestra-thesis` の [verify_thesis.ps1](../../paper-orchestra-thesis/scripts/verify_thesis.ps1) を実行し、参考文献の初出順とビルド整合性を確認する。
