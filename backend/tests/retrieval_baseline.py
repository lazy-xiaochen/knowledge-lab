"""CPU-only statistical baseline for the isolated evaluation. No weights or chat endpoint.

Fits character n-gram TF-IDF on the reference collection (no questions, qrels or user data).
Use a fixed hash space to encode unseen vocabulary and BM25 over the candidates to rerank.
"""

import json
import math
import re
from collections import Counter
from hashlib import blake2s
from http.server import BaseHTTPRequestHandler, HTTPServer

from tests.evaluate_rag import CORPUS

DIM = 1024


def terms(text):
    for word in re.findall(r"[\u3400-\u9fff]+|[a-z0-9]+", text.lower()):
        if word.isascii():
            yield word
        else:
            for size in (1, 2, 3):
                for offset in range(len(word) - size + 1):
                    yield word[offset : offset + size]


def document_frequency(collection):
    return Counter(t for doc in collection for t in set(terms(doc)))


FREQUENCY = document_frequency([title + "\n" + body for title, body in CORPUS.values()])


def encode(text):
    result = [0.0] * DIM
    for term, count in Counter(terms(text)).items():
        key = int.from_bytes(blake2s(term.encode(), digest_size=4).digest())
        idf = 1 + math.log((1 + len(CORPUS)) / (1 + FREQUENCY[term]))
        result[key % DIM] += (1 if key & DIM else -1) * (1 + math.log(count)) * idf
    return result


def bm25(query, documents):
    frequencies = document_frequency(documents)
    counts = [Counter(terms(text)) for text in documents]
    average = sum(c.total() for c in counts) / len(counts) or 1
    scores = []
    for counter in counts:
        k = 1.5 * (0.25 + 0.75 * counter.total() / average)
        score = 0
        for term in set(terms(query)):
            df = frequencies[term]
            weight = math.log(1 + (len(documents) - df + 0.5) / (df + 0.5))
            score += weight * counter[term] * 2.5 / (counter[term] + k)
        scores.append(score)
    return scores


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        size = int(self.headers.get("Content-Length", 0))
        if not 0 < size <= 500_000 or self.headers.get_content_type() != "application/json":
            self.send_error(400)
            return
        payload = json.loads(self.rfile.read(size))
        if self.path == "/v1/embeddings" and payload["model"] == "tfidf":
            result = {
                "data": [
                    {"index": i, "embedding": encode(t)} for i, t in enumerate(payload["input"])
                ]
            }
        elif self.path == "/v1/rerank" and payload["model"] == "bm25":
            scores = bm25(payload["query"], payload["documents"])
            result = {
                "results": [
                    {"index": i, "relevance_score": score} for i, score in enumerate(scores)
                ]
            }
        else:
            self.send_error(404)
            return
        data = json.dumps(result).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", 18741), Handler).serve_forever()
