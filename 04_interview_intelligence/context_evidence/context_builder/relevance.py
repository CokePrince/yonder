"""Local lexical relevance over already authorized evidence; no model or provider."""
from collections import Counter
from math import log, sqrt
import re


_STOP = set("之前 这个 那个 觉得 时候 然后 现在 就是 还是 什么 怎么 可以 一个 一些 我们 你们 他们 的是 是的 有没有".split())
_EN_STOP = set("a an the i you we it is are was were do does did to of in on for and or that this with about what how".split())


def terms(text):
    result = set()
    for part in re.findall(r"[\u4e00-\u9fff]+|[a-z0-9]+", text.casefold()):
        if re.fullmatch(r"[\u4e00-\u9fff]+", part):
            result.update(part[i:i + 2] for i in range(len(part) - 1)
                          if part[i:i + 2] not in _STOP)
        elif part not in _EN_STOP:
            result.add(part)
    return result


def relevance_scores(texts, query):
    """IDF-weighted overlap, length normalized; values are not confidence scores."""
    documents = [terms(text) for text in texts]
    frequencies = Counter(term for document in documents for term in document)
    wanted = terms(query)
    return [sum(log(1 + len(documents) / frequencies[term]) for term in wanted & document)
            / sqrt(max(1, len(document))) for document in documents]
