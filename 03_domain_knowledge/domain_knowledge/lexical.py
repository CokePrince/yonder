"""Small in-memory BM25 index with Chinese bigrams and English words."""
from collections import Counter
from math import log
import re


_STOP = set("之前 这个 那个 觉得 时候 然后 现在 就是 还是 什么 怎么 可以 一个 一些 我们 你们 他们 的是 是的 有没有".split())
_EN_STOP = set("a an the i you we it is are was were do does did to of in on for and or that this with about what how".split())


def tokenize(text):
    tokens = []
    for part in re.findall(r"[\u4e00-\u9fff]+|[a-z0-9]+", text.casefold()):
        if re.fullmatch(r"[\u4e00-\u9fff]+", part):
            tokens.extend(part[i:i + 2] for i in range(len(part) - 1)
                          if part[i:i + 2] not in _STOP)
        elif part not in _EN_STOP:
            tokens.append(part)
    return tokens


class LexicalIndex:
    def __init__(self, texts):
        self.documents = [Counter(tokenize(text)) for text in texts]
        self.frequencies = Counter(term for document in self.documents for term in document)
        self.lengths = [sum(document.values()) for document in self.documents]
        self.average = sum(self.lengths) / max(1, len(self.lengths)) or 1

    def scores(self, query):
        wanted = set(tokenize(query))
        count = len(self.documents)
        scores = []
        for document, length in zip(self.documents, self.lengths):
            shared = wanted & document.keys()
            # One Chinese bigram (e.g. "规格") is usually too broad for a
            # definition-only match. Explicit aliases bypass this fallback.
            if len(shared) < 2 and not any(re.fullmatch(r"[a-z][a-z0-9]{2,}", term) for term in shared):
                scores.append(0.0)
                continue
            score = 0.0
            for term in shared:
                frequency = document[term]
                idf = log(1 + (count - self.frequencies[term] + 0.5) / (self.frequencies[term] + 0.5))
                score += idf * frequency * 2.2 / (frequency + 1.2 * (0.25 + 0.75 * length / self.average))
            scores.append(score)
        return scores
