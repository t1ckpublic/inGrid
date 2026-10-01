"""轻量 BM25 检索：把 references/ 法规知识库切块建索引，为 LLM 审查提供 RAG 上下文。

纯 Python 实现，无外部依赖；英文按词、中文按 bigram 切词。
"""
from __future__ import annotations

import math
import re
from functools import lru_cache

from ..config import REFERENCES_DIR

_CJK = re.compile(r"[一-鿿]")
_WORD = re.compile(r"[a-z0-9]+")


def _tokenize(text: str) -> list[str]:
    """英文小写单词 + CJK bigram。"""
    text = text.lower()
    tokens = _WORD.findall(text)
    cjk_chars = _CJK.findall(text)
    tokens.extend(a + b for a, b in zip(cjk_chars, cjk_chars[1:]))
    return tokens


def _chunk_markdown(name: str, text: str) -> list[dict]:
    """按 ##/### 标题切块，保留来源文件与标题路径。"""
    chunks: list[dict] = []
    heading: list[str] = []
    buf: list[str] = []

    def flush() -> None:
        body = "\n".join(buf).strip()
        if len(body) < 40:
            return
        chunks.append({
            "source": name,
            "heading": " > ".join(heading) or name,
            "text": body[:1800],
        })

    for line in text.splitlines():
        if re.match(r"^#{2,3}\s", line):
            flush()
            title = line.lstrip("#").strip()
            level = 2 if line.startswith("## ") else 3
            heading[:] = heading[: level - 2] + [title]
            buf = [line]
        else:
            buf.append(line)
    flush()
    return chunks


class _BM25:
    def __init__(self, docs: list[list[str]], k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.docs = docs
        self.doc_len = [len(d) for d in docs]
        self.avgdl = (sum(self.doc_len) / len(self.doc_len)) or 1.0
        self.df: dict[str, int] = {}
        self.tf: list[dict[str, int]] = []
        for doc in docs:
            freq: dict[str, int] = {}
            for tok in doc:
                freq[tok] = freq.get(tok, 0) + 1
            self.tf.append(freq)
            for tok in freq:
                self.df[tok] = self.df.get(tok, 0) + 1
        self.n = len(docs)

    def score(self, query: list[str], idx: int) -> float:
        total = 0.0
        for tok in query:
            df = self.df.get(tok)
            if not df:
                continue
            idf = math.log(1 + (self.n - df + 0.5) / (df + 0.5))
            f = self.tf[idx].get(tok, 0)
            denom = f + self.k1 * (1 - self.b + self.b * self.doc_len[idx] / self.avgdl)
            total += idf * (f * (self.k1 + 1)) / (denom or 1e-9)
        return total


@lru_cache(maxsize=1)
def _index():
    chunks: list[dict] = []
    if REFERENCES_DIR.exists():
        for path in sorted(REFERENCES_DIR.glob("*.md")):
            chunks.extend(_chunk_markdown(path.name, path.read_text(encoding="utf-8")))
    bm25 = _BM25([_tokenize(c["heading"] + "\n" + c["text"]) for c in chunks]) if chunks else None
    return chunks, bm25


def retrieve(query: str, k: int = 6) -> list[dict]:
    """返回与 query 最相关的知识块 [{source, heading, text, score}]。"""
    chunks, bm25 = _index()
    if not bm25:
        return []
    q_tokens = _tokenize(query)
    scored = [(bm25.score(q_tokens, i), i) for i in range(len(chunks))]
    scored.sort(reverse=True)
    return [
        {**chunks[i], "score": round(s, 3)}
        for s, i in scored[:k]
        if s > 0
    ]


def knowledge_stats() -> dict:
    chunks, _ = _index()
    sources = sorted({c["source"] for c in chunks})
    return {"chunks": len(chunks), "sources": sources}
