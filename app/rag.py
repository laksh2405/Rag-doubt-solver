from functools import lru_cache
from fastembed import TextEmbedding
from fastembed.rerank.cross_encoder import TextCrossEncoder
from .db import connect

@lru_cache
def embedder():
    return TextEmbedding("BAAI/bge-small-en-v1.5")

@lru_cache
def reranker():
    return TextCrossEncoder("Xenova/ms-marco-MiniLM-L-6-v2")

def chunk(text, size=800):
    """Group paragraphs into chunks of roughly `size` characters."""
    out, cur = [], ""
    parts = [p[i:i + size].strip() for p in text.split("\n\n") for i in range(0, len(p), size)]
    for p in filter(None, parts):
        if cur and len(cur) + len(p) > size:
            out.append(cur)
            cur = ""
        cur = f"{cur}\n\n{p}".strip()
    return out + [cur] if cur else out

def ingest(course_id, lesson, text):
    pieces = chunk(text)
    vectors = list(embedder().embed(pieces))
    with connect() as conn, conn.transaction():
        conn.execute("DELETE FROM chunks WHERE course_id=%s AND lesson=%s", (course_id, lesson))
        for content, vec in zip(pieces, vectors):
            conn.execute(
                "INSERT INTO chunks (course_id, lesson, content, embedding) VALUES (%s,%s,%s,%s)",
                (course_id, lesson, content, vec))
    return len(pieces)

def remove_file(course_id, name):
    with connect() as conn:
        cur = conn.execute(
            "DELETE FROM chunks WHERE course_id=%s AND (lesson=%s OR starts_with(lesson, %s))",
            (course_id, name, name + " p."),
        )
        return cur.rowcount

# Vector + keyword search, merged with Reciprocal Rank Fusion.
# Both branches filter by course, so other courses never reach the LLM.
HYBRID = """
WITH v AS (
  SELECT id, row_number() OVER (ORDER BY embedding <=> %(vec)s) AS r
  FROM chunks WHERE course_id = ANY(%(courses)s)
  ORDER BY embedding <=> %(vec)s LIMIT 20
), k AS (
  SELECT id, row_number() OVER (ORDER BY ts_rank_cd(tsv, query) DESC) AS r
  FROM chunks,
       (SELECT replace(plainto_tsquery('english', %(q)s)::text, '&', '|')::tsquery AS query) s
  WHERE course_id = ANY(%(courses)s) AND tsv @@ query
  ORDER BY r LIMIT 20
)
SELECT c.lesson, c.content
FROM (SELECT id, sum(1.0 / (60 + r)) AS score
      FROM (SELECT * FROM v UNION ALL SELECT * FROM k) u GROUP BY id) f
JOIN chunks c USING (id)
ORDER BY f.score DESC LIMIT 20
"""

def list_course_chunks(courses, limit=30, file_name=None):
    """Fetch ordered chunks for a course, optionally filtered to a single uploaded file."""
    with connect() as conn:
        if file_name:
            rows = conn.execute(
                """SELECT lesson, content FROM chunks
                   WHERE course_id = ANY(%s)
                     AND (lesson = %s OR starts_with(lesson, %s))
                   ORDER BY id ASC LIMIT %s""",
                (courses, file_name, file_name + " p.", limit),
            ).fetchall()
        else:
            rows = conn.execute(
                """SELECT lesson, content FROM chunks
                   WHERE course_id = ANY(%s)
                   ORDER BY id ASC LIMIT %s""",
                (courses, limit),
            ).fetchall()
    return [{"lesson": l, "content": c} for l, c in rows]


def list_course_files_detailed(courses):
    """Return distinct uploaded files/lessons with chunk counts, newest first."""
    with connect() as conn:
        rows = conn.execute(
            """SELECT CASE WHEN position(' p.' IN lesson) > 0
                           THEN split_part(lesson, ' p.', 1)
                           ELSE lesson END AS base_name,
                      count(*) AS chunks,
                      max(id) AS last_id
               FROM chunks
               WHERE course_id = ANY(%s)
               GROUP BY base_name
               ORDER BY last_id DESC""",
            (courses,),
        ).fetchall()
    return [{"name": name, "chunks": int(cnt)} for name, cnt, _ in rows]


def list_course_files(courses):
    """Return distinct base filenames/lessons indexed for the given courses, newest first."""
    return [f["name"] for f in list_course_files_detailed(courses)]


def get_course_chunk_count(courses):
    with connect() as conn:
        return conn.execute(
            "SELECT count(*) FROM chunks WHERE course_id = ANY(%s)", (courses,)
        ).fetchone()[0]


def retrieve(question, courses, top_k=4):
    vec = next(iter(embedder().query_embed(question)))
    with connect() as conn:
        rows = conn.execute(HYBRID, {"vec": vec, "q": question, "courses": courses}).fetchall()
    if not rows:
        return []
    scores = reranker().rerank(question, [r[1] for r in rows])
    ranked = sorted(zip(scores, rows), key=lambda x: x[0], reverse=True)[:top_k]
    return [{"lesson": l, "content": c, "score": float(s)} for s, (l, c) in ranked]
