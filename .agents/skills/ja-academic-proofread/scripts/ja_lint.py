#!/usr/bin/env python3
"""Static Japanese academic prose linter for LaTeX thesis files."""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

# Resolve thesis directory dynamically without relying on non-ASCII CLI args
REPO_ROOT = Path(__file__).resolve().parents[4]
DOCS_DIR = REPO_ROOT / "docs"
THESIS_DIR = next(
    (d for d in DOCS_DIR.iterdir() if d.is_dir() and (d / "backmatter" / "references.tex").exists()),
    None,
)

TARGET_REL_PATHS = [
    "frontmatter/abstract.tex",
    "chapters/01_introduction.tex",
    "chapters/02_research_background.tex",
    "chapters/03_preliminaries.tex",
    "chapters/04_related_work.tex",
    "chapters/05_system.tex",
    "chapters/06_evaluation.tex",
    "chapters/07_conclusion.tex",
]

VARIANT_GROUPS = [
    ("サーバ系", [r"サーバー", r"サーバ(?!ー)"]),
    ("センサ系", [r"センサー", r"センサ(?!ー)"]),
    ("ルータ系", [r"ルーター", r"ルータ(?!ー)"]),
    ("インタフェース系", [r"インターフェース", r"インタフェース"]),
    ("カメラ呼称", [r"トレイルカメラ", r"センサカメラ"]),
    ("句読点", [r"、|。", r"，|．"]),
]

SUBJECTIVE_OR_AI_SLOP = [
    "非常に",
    "とても",
    "極めて",
    "画期的",
    "シームレス",
    "劇的",
    "圧倒的",
    "と思われる",
    "と考えられる",
    "と言える",
    "といえる",
    "であるといえる",
]

PAST_ENDINGS = ("した", "であった", "となった", "なかった", "できた", "示した", "行った", "述べた")


def strip_latex_for_prose(line: str) -> str:
    # Remove comments
    line = re.sub(r"(?<!\\)%.*$", "", line)
    # Remove \writehere{...}
    line = re.sub(r"\\writehere\{.*\}", "", line)
    # Remove \cite{...}, \label{...}, \ref{...}
    line = re.sub(r"\\cite\{[^}]*\}", "", line)
    line = re.sub(r"\\label\{[^}]*\}", "", line)
    line = re.sub(r"\\ref\{[^}]*\}", "X", line)
    line = re.sub(r"\\texorpdfstring\{([^}]*)\}\{[^}]*\}", r"\1", line)
    # Unwrap simple formatting commands
    line = re.sub(r"\\(?:textbf|emph|mathrm|text)\{([^}]*)\}", r"\1", line)
    # Remove math delimiters and \,
    line = line.replace(r"\,", " ")
    line = re.sub(r"\$[^$]*\$", "X", line)
    # Remove remaining commands
    line = re.sub(r"\\[a-zA-Z]+\*?(?:\[[^\]]*\])?(?:\{[^}]*\})?", "", line)
    return line.strip()


def is_prose_line(raw: str, in_skip_env: bool) -> tuple[bool, bool]:
    s = raw.strip()
    if re.search(r"\\begin\{(table|figure|equation|tabular|tabularx)\}", s):
        return False, True
    if re.search(r"\\end\{(table|figure|equation|tabular|tabularx)\}", s):
        return False, False
    if in_skip_env:
        return False, True
    if not s or s.startswith("%"):
        return False, False
    if re.match(r"^\\(chapter|section|subsection|subsubsection|label|thispagestyle|phantomsection|addcontentsline|writehere|begin|end|item\b)", s):
        # Still allow \item text
        if s.startswith(r"\item"):
            return True, False
        return False, False
    return True, False


def get_ending_class(sent: str) -> str:
    s = sent.rstrip("．。 ")
    for suf in ("である", "となる", "できる", "ている", "される", "られる", "いる", "ある", "する", "した", "った", "ない"):
        if s.endswith(suf):
            return suf
    return s[-3:] if len(s) >= 3 else s


def main() -> int:
    if THESIS_DIR is None:
        print("ERROR: Could not locate thesis directory.", file=sys.stderr)
        return 1

    all_text_for_variants: list[tuple[str, int, str]] = []
    issues: list[tuple[str, str, int, str]] = []  # (severity, file, line, msg)

    for rel in TARGET_REL_PATHS:
        path = THESIS_DIR / rel
        if not path.exists():
            continue
        lines = path.read_text(encoding="utf-8").splitlines()
        in_skip = False
        in_conclusion_summary = False
        ending_streak: list[tuple[int, str]] = []

        for idx, raw in enumerate(lines, start=1):
            if rel.endswith("07_conclusion.tex"):
                if r"\section{本研究のまとめ}" in raw:
                    in_conclusion_summary = True
                elif r"\section{今後の課題}" in raw:
                    in_conclusion_summary = False

            ok, in_skip = is_prose_line(raw, in_skip)
            if not ok:
                ending_streak.clear()
                continue

            cleaned = strip_latex_for_prose(raw)
            if not cleaned:
                continue
            all_text_for_variants.append((rel, idx, cleaned))

            # Split into sentences by ． or 。
            sents = [x.strip() for x in re.split(r"(?<=[．。])", cleaned) if x.strip()]
            for sent in sents:
                if not (sent.endswith("．") or sent.endswith("。")):
                    continue
                body = sent.rstrip("．。")
                length = len(sent)

                if length > 110:
                    issues.append(("WARN-LONG", rel, idx, f"長文({length}字): {sent[:45]}..."))
                commas = sent.count("，") + sent.count("、")
                if commas >= 5:
                    issues.append(("WARN-COMMA", rel, idx, f"読点過多({commas}個): {sent[:45]}..."))
                if re.search(r"の[^，。．、]{1,12}の[^，。．、]{1,12}の", sent):
                    issues.append(("INFO-NO", rel, idx, f"助詞「の」3連続候補: {sent[:45]}..."))
                if len(re.findall(r"が[，、]", sent)) >= 2:
                    issues.append(("WARN-GA", rel, idx, f"接続助詞「が，」重複: {sent[:45]}..."))

                for w in SUBJECTIVE_OR_AI_SLOP:
                    if w in sent:
                        issues.append(("WARN-STYLE", rel, idx, f"主観/AI調表現「{w}」: {sent[:45]}..."))

                # Tense checks
                is_past = any(body.endswith(pe) for pe in PAST_ENDINGS)
                if not rel.endswith("07_conclusion.tex") and is_past:
                    issues.append(("WARN-TENSE", rel, idx, f"本文に過去形混入: ...{sent[-25:]}"))
                elif rel.endswith("07_conclusion.tex") and in_conclusion_summary and not is_past:
                    issues.append(("WARN-TENSE", rel, idx, f"7.1節(まとめ)に現在形混入: ...{sent[-25:]}"))

                # Ending streak
                ec = get_ending_class(sent)
                if ending_streak and ending_streak[-1][1] == ec:
                    ending_streak.append((idx, ec))
                else:
                    ending_streak = [(idx, ec)]
                if len(ending_streak) == 3:
                    issues.append(("INFO-STREAK", rel, idx, f"同一文末「{ec}」3連続"))

    # Variant check across entire thesis prose
    print("=== 1. 表記ゆれチェック（全章横断） ===")
    variant_found = False
    for gname, pats in VARIANT_GROUPS:
        counts = {}
        examples = {}
        for pat in pats:
            hits = []
            for rel, idx, txt in all_text_for_variants:
                if re.search(pat, txt):
                    hits.append(f"{Path(rel).name}:{idx}")
            if hits:
                counts[pat] = len(hits)
                examples[pat] = hits[:3]
        if len(counts) > 1:
            variant_found = True
            detail = " vs ".join(f"{k}({v}件 例:{','.join(examples[k])})" for k, v in counts.items())
            print(f"  [VARIANT] {gname}: {detail}")
    if not variant_found:
        print("  OK: 主要用語・句読点の表記ゆれなし")

    print(f"\n=== 2. 文体・長文・時制・リズム検出結果（計 {len(issues)} 件） ===")
    by_type: dict[str, int] = {}
    for sev, rel, idx, msg in issues:
        by_type[sev] = by_type.get(sev, 0) + 1
    for k, v in sorted(by_type.items()):
        print(f"  {k}: {v} 件")

    print("\n--- 詳細一覧 ---")
    for sev, rel, idx, msg in issues:
        print(f"[{sev}] {Path(rel).name}:{idx} | {msg}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
