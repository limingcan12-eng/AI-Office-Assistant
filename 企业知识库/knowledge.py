"""Evidence retrieval for explicitly selected Markdown and text documents."""

import argparse
import json
import math
import re
from collections import Counter
from pathlib import Path


def terms(text):
    tokens = set(re.findall(r"[a-z0-9_]+", text.lower()))
    for word in re.findall(r"[\u3400-\u9fff]+", text):
        tokens.update(word[i:i + 2] for i in range(len(word) - 1))
    return tokens


def passages(paths):
    for path in paths:
        if path.suffix.lower() not in {".md", ".txt"}:
            raise ValueError(f"不支持的文件类型：{path.name}")
        text = path.read_text(encoding="utf-8-sig")
        for match in re.finditer(r"[^\n]+(?:\n[^\n]+)*", text):
            excerpt = match.group().strip()
            if excerpt and not excerpt.startswith("```"):
                yield str(path), text.count("\n", 0, match.start()) + 1, excerpt


def answer(question, paths, limit=3):
    query = terms(question)
    corpus = [(source, line, text, terms(text)) for source, line, text in passages(paths)]
    frequency = Counter(token for _, _, _, tokens in corpus for token in tokens & query)
    ranked = []
    for source, line, text, tokens in corpus:
        overlap = query & tokens
        if len(overlap) < min(2, len(query)) or not overlap:
            continue
        score = sum(math.log1p(len(corpus) / frequency[token]) for token in overlap) / math.sqrt(max(1, len(tokens)))
        ranked.append((score, source, line, text))
    ranked.sort(key=lambda item: (-item[0], item[1], item[2]))
    evidence = [{"source": source, "line": line, "excerpt": text}
                for _, source, line, text in ranked[:limit]]
    return {"status": "evidence_found" if evidence else "no_evidence", "evidence": evidence,
            "answer": "\n\n".join(f"[{i}] {item['excerpt']}" for i, item in enumerate(evidence, 1))
            if evidence else "选定的文档中未找到足够证据。"}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("question")
    cli.add_argument("documents", nargs="+", type=Path)
    args = cli.parse_args()
    print(json.dumps(answer(args.question, args.documents), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
