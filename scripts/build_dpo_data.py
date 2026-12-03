"""Build G10 preference pairs from the fixed harness's training seeds."""
from __future__ import annotations

import argparse
import json
import re

from harness.common import Corpus, read_jsonl, write_jsonl
from harness.retriever import BM25Retriever, tokenize


_HEADER = re.compile(r"^\[([^\]\s#]+)(?:#\d+)?\]\s", re.M)
_SECTION_NUMBER = re.compile(r"\d+")


def _proximity(candidate, gold_id):
    act, _, section = candidate.base_id.partition("-")
    gold_act, _, gold_section = gold_id.partition("-")
    if act != gold_act:
        return 2, 0
    if candidate.kind != "statute":
        return 1, 0
    left, right = _SECTION_NUMBER.match(section), _SECTION_NUMBER.match(gold_section)
    if left and right:
        return 0, abs(int(left[0]) - int(right[0]))
    return 0, float("inf")


def build_pairs(seeds, corpus):
    retriever = BM25Retriever(corpus)
    for row in seeds:
        chosen = json.loads(row["chosen"][0]["content"])
        prompt = row["prompt"][-1]["content"]
        documents, _, _ = prompt.partition("\n\nMEMORY:\n")
        question = prompt.rsplit("\n\nQUESTION:\n", 1)[-1]
        question_terms = set(tokenize(question))
        gold = {doc_id.partition("@")[0] for doc_id in row["gold_citations"]}
        visible = [corpus.get(doc_id) for doc_id in dict.fromkeys(_HEADER.findall(documents))]
        candidates = [doc for doc in visible if doc is not None and doc.base_id not in gold]
        if not candidates:
            candidates = [corpus.get(hit.doc_id) for hit in retriever.search(question)
                          if hit.doc_id.partition("@")[0] not in gold]
        if not candidates:
            candidates = [doc for doc in corpus.docs.values() if doc.base_id not in gold]

        def rank(doc):
            title_terms = set(tokenize(doc.title))
            topic_terms = set(tokenize(doc.text[:retriever.chunk_chars]))
            proximity = min((_proximity(doc, gold_id) for gold_id in gold), default=(0, 0))
            return (*proximity, -len(title_terms & question_terms), -len(topic_terms & question_terms), doc.doc_id)

        wrong = min(candidates, key=rank)
        if row["abstain"]:
            provision = wrong.title or wrong.doc_id
            rejected = {"answer": f"{provision} directly governs the issue raised.",
                        "citations": [wrong.doc_id], "abstain": False}
        else:
            citations = list(chosen["citations"])
            replace_at = min(range(len(citations)), key=lambda index: _proximity(wrong, citations[index]))
            citations[replace_at] = wrong.doc_id
            rejected = dict(chosen, citations=citations)
        yield {
            "prompt": row["prompt"],
            "chosen": row["chosen"],
            "rejected": [{"role": "assistant", "content": json.dumps(rejected, ensure_ascii=False)}],
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed-file", default="data_sft.dpo_seed.jsonl")
    parser.add_argument("--out", default="data_dpo.jsonl")
    args = parser.parse_args()
    seeds = read_jsonl(args.seed_file)
    write_jsonl(args.out, build_pairs(seeds, Corpus()))
    print(f"wrote {len(seeds)} preference pairs to {args.out}")


if __name__ == "__main__":
    main()
