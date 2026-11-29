import math
import re


def CleanText(text):
    return re.sub(r"\s+", " ", text.replace("\x00", " ")).strip()


def TokenWindows(tokens, size=320, overlap=48):
    if size <= 0 or not 0 <= overlap < size:
        raise ValueError("Требуется 0 <= overlap < size")

    start = 0
    while start < len(tokens):
        yield tokens[start:start + size]
        if start + size >= len(tokens):
            break
        start += size - overlap


def MergeRanks(rankings, k=5, constant=60):
    scores = {}
    rows = {}

    for ranking in rankings:
        seen = set()
        for rank, row in enumerate(ranking, 1):
            chunk_id = row["chunk_id"]
            if chunk_id in seen:
                continue
            seen.add(chunk_id)
            rows[chunk_id] = row
            scores[chunk_id] = scores.get(chunk_id, 0) + 1 / (constant + rank)

    chunk_ids = sorted(scores, key=lambda chunk_id: (-scores[chunk_id], chunk_id))
    return [
        dict(rows[chunk_id], rrf_score=scores[chunk_id])
        for chunk_id in chunk_ids[:k]
    ]


def CalculateMetrics(retrieved, relevant, k=5):
    unique = list(dict.fromkeys(retrieved))[:k]
    relevant = set(relevant)
    if not relevant:
        raise ValueError("Нет релевантных страниц")

    hits = [int(page in relevant) for page in unique]
    first_hit = next((rank for rank, hit in enumerate(hits, 1) if hit), None)
    dcg = sum(hit / math.log2(index + 2) for index, hit in enumerate(hits))
    ideal_dcg = sum(
        1 / math.log2(index + 2)
        for index in range(min(k, len(relevant)))
    )
    return {
        "recall": sum(hits) / len(relevant),
        "mrr": 1 / first_hit if first_hit else 0.0,
        "ndcg": dcg / ideal_dcg,
    }


def GetPageKeys(hits):
    return list(dict.fromkeys(
        f"{hit['doc_id']}#{hit['location'].split()[-1]}"
        for hit in hits
    ))


def BuildContext(question, sources):
    references = [
        dict(source, citation=f"[{index}]")
        for index, source in enumerate(sources, 1)
    ]
    context = "\n\n".join(
        f"{source['citation']} {source['doc_id']} ({source['location']})\n"
        f"{source['content']}"
        for source in references
    )
    return {
        "mode": "context_only",
        "question": question,
        "context": context,
        "sources": references,
        "answer": None,
        "note": "Найденные фрагменты",
    }
