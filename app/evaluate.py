import json
import math
import statistics
import time
from pathlib import Path

from .core import CalculateMetrics, GetPageKeys
from .pipeline import MODEL_NAME, PIPELINE_VERSION, ConnectDatabase, Search


def Evaluate():
    questions_path = Path(__file__).resolve().parents[1] / "evaluation/questions.json"
    questions = json.loads(questions_path.read_text(encoding="utf-8"))
    with ConnectDatabase() as connection:
        indexed = {
            row["doc_id"]
            for row in connection.execute("SELECT doc_id FROM documents").fetchall()
        }

    required = {
        page["doc_id"]
        for question in questions
        for page in question["relevant_pages"]
    }
    if not required <= indexed:
        raise ValueError(f"Нет в индексе: {sorted(required - indexed)}")

    Search("проверка поиска", k=1)
    report = {
        "model": MODEL_NAME,
        "pipeline": PIPELINE_VERSION,
        "level": "топ-30 фрагментов → уникальные страницы → топ-5",
        "note": "Учебная выборка; отдельного test split нет.",
        "modes": {},
    }
    for mode in ["text", "vector", "hybrid"]:
        rows = []
        negatives = []
        for question in questions:
            started_at = time.perf_counter()
            hits = Search(question["question"], mode=mode, k=30)
            elapsed_ms = (time.perf_counter() - started_at) * 1000
            retrieved = GetPageKeys(hits)
            relevant = [
                f"{page['doc_id']}#{page['page']}"
                for page in question["relevant_pages"]
            ]
            if not relevant:
                negatives.append({
                    "id": question["id"],
                    "question": question["question"],
                    "retrieved_pages": retrieved[:5],
                    "status": "Ответа нет; автоотказ не реализован.",
                })
                continue

            metrics = CalculateMetrics(retrieved, relevant, k=5)
            rows.append({
                "id": question["id"],
                "question": question["question"],
                "recall_at_3": CalculateMetrics(retrieved, relevant, k=3)["recall"],
                "mrr_at_5": metrics["mrr"],
                "ndcg_at_5": metrics["ndcg"],
                "hit_at_1": float(bool(retrieved) and retrieved[0] in relevant),
                "latency_ms": elapsed_ms,
                "relevant_pages": relevant,
                "retrieved_pages": retrieved[:5],
            })

        latencies = sorted(row["latency_ms"] for row in rows)
        metric_names = ["recall_at_3", "mrr_at_5", "ndcg_at_5", "hit_at_1"]
        report["modes"][mode] = {
            "mean": {
                name: statistics.mean(row[name] for row in rows)
                for name in metric_names
            },
            "p95_ms": latencies[math.ceil(0.95 * len(latencies)) - 1],
            "queries": rows,
            "negative_queries": negatives,
        }
    return report
