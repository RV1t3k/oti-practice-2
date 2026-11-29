import hashlib
import os
from functools import lru_cache
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from sentence_transformers import SentenceTransformer

from .core import BuildContext, MergeRanks, TokenWindows
from .documents import ReadPdf

MODEL_NAME = "intfloat/multilingual-e5-small"
PIPELINE_VERSION = "office-pdf:e5-small:tokens320:overlap48:v2"


@lru_cache(maxsize=1)
def GetModel():
    return SentenceTransformer(MODEL_NAME, device="cpu")


def ConnectDatabase():
    return psycopg.connect(
        os.environ["DATABASE_URL"],
        row_factory=dict_row,
    )


def FormatVector(vector):
    return "[" + ",".join(str(float(value)) for value in vector) + "]"


def PrepareChunks(doc_id, digest, pages, encoder):
    chunks = []
    for location, text in pages:
        tokens = encoder.tokenizer.encode(text, add_special_tokens=False)
        for index, window in enumerate(TokenWindows(tokens), 1):
            content = encoder.tokenizer.decode(window, skip_special_tokens=True)
            identity = f"{doc_id}|{digest}|{PIPELINE_VERSION}|{location}|{index}"
            chunk_id = hashlib.sha256(identity.encode()).hexdigest()
            chunks.append((chunk_id, location, content))
    return chunks


def IndexDocument(path, doc_id):
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    with ConnectDatabase() as connection:
        connection.execute(
            "SELECT pg_advisory_xact_lock(hashtext(%s))",
            (doc_id,),
        )
        previous = connection.execute(
            "SELECT * FROM documents WHERE doc_id=%s",
            (doc_id,),
        ).fetchone()
        if (
            previous
            and previous["sha256"] == digest
            and previous["pipeline_version"] == PIPELINE_VERSION
        ):
            return None

        pages = ReadPdf(path)
        encoder = GetModel()
        chunks = PrepareChunks(doc_id, digest, pages, encoder)
        vectors = encoder.encode(
            ["passage: " + doc_id + "\n" + chunk[2] for chunk in chunks],
            normalize_embeddings=True,
            batch_size=16,
        )
        connection.execute("DELETE FROM documents WHERE doc_id=%s", (doc_id,))
        connection.execute(
            "INSERT INTO documents(doc_id,sha256,pipeline_version) "
            "VALUES (%s,%s,%s)",
            (doc_id, digest, PIPELINE_VERSION),
        )
        with connection.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO chunks(chunk_id,doc_id,location,content,embedding) "
                "VALUES (%s,%s,%s,%s,%s::vector)",
                [
                    (chunk_id, doc_id, location, content, FormatVector(vector))
                    for (chunk_id, location, content), vector in zip(chunks, vectors)
                ],
            )

    return {"doc_id": doc_id, "pages": len(pages), "chunks": len(chunks)}


def Ingest(root=Path("/data")):
    root = Path(root)
    if not root.is_dir():
        raise ValueError(f"Нет каталога: {root}")

    files = sorted(
        path for path in root.rglob("*")
        if path.is_file() and path.suffix.lower() == ".pdf"
    )
    if not files:
        raise ValueError("Нет PDF; база сохранена")

    result = {"indexed": [], "skipped": [], "deleted": [], "errors": []}
    live_documents = [path.relative_to(root).as_posix() for path in files]
    for path, doc_id in zip(files, live_documents):
        try:
            indexed = IndexDocument(path, doc_id)
            if indexed is None:
                result["skipped"].append(doc_id)
            else:
                result["indexed"].append(indexed)
        except Exception as error:
            result["errors"].append({"doc_id": doc_id, "error": str(error)})

    with ConnectDatabase() as connection:
        removed = connection.execute(
            "DELETE FROM documents WHERE NOT (doc_id=ANY(%s)) RETURNING doc_id",
            (live_documents,),
        ).fetchall()
        result["deleted"] = [row["doc_id"] for row in removed]
        connection.execute("ANALYZE chunks")

    return result


def Search(question, mode="hybrid", k=5):
    if mode not in {"vector", "text", "hybrid"}:
        raise ValueError("mode: vector, text, hybrid")
    if not question.strip() or len(question) > 2000 or not 1 <= k <= 100:
        raise ValueError("question: 1–2000 символов; k: 1–100")

    candidate_count = max(30, k)
    vector_hits = []
    text_hits = []
    with ConnectDatabase() as connection:
        if mode in {"vector", "hybrid"}:
            encoder = GetModel()
            if len(encoder.tokenizer.encode("query: " + question)) > 512:
                raise ValueError("Вопрос длиннее 512 токенов")

            vector = FormatVector(encoder.encode(
                "query: " + question,
                normalize_embeddings=True,
            ))
            connection.execute("SET LOCAL hnsw.ef_search = 100")
            vector_hits = connection.execute(
                "SELECT chunk_id,doc_id,location,content, "
                "1-(embedding <=> %s::vector) AS cosine FROM chunks "
                "ORDER BY embedding <=> %s::vector LIMIT %s",
                (vector, vector, candidate_count),
            ).fetchall()

        if mode in {"text", "hybrid"}:
            text_hits = connection.execute(
                "WITH q AS (SELECT websearch_to_tsquery('russian', %s) "
                "|| websearch_to_tsquery('simple', %s) AS query) "
                "SELECT chunk_id,doc_id,location,content, "
                "ts_rank_cd(search_tsv,query) AS text_score FROM chunks,q "
                "WHERE search_tsv @@ query "
                "ORDER BY text_score DESC,chunk_id LIMIT %s",
                (question, question, candidate_count),
            ).fetchall()

    if mode == "vector":
        return vector_hits[:k]
    if mode == "text":
        return text_hits[:k]
    return MergeRanks([vector_hits, text_hits], k=k)


def PrepareContext(question, mode="hybrid", k=5):
    return BuildContext(question, Search(question, mode=mode, k=k))
