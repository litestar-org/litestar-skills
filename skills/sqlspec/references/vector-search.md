# Vector Search

- [Backend Matrix](#backend-matrix)
- [Oracle `VECTOR_DISTANCE` & Intent Search](#oracle-vector_distance--intent-search)
- [Embedding Helper & SQL Cache](#embedding-helper--sql-cache)
- [Schema Sketch & Vertex AI Settings](#schema-sketch--vertex-ai-settings)
- [PostgreSQL & Spanner Search Dialects](#postgresql--spanner-search-dialects)

For MCP tool execution and agent serving, see the `litestar-mcp` skill.

## Backend Matrix

| Backend | Distance operator | Similarity | Row limit |
| --- | --- | --- | --- |
| Oracle | `VECTOR_DISTANCE(:a, :b, COSINE)` | `1 - VECTOR_DISTANCE(...)` | `FETCH FIRST :n ROWS ONLY` |
| PostgreSQL + pgvector | `:a <=> :b` | `1 - (:a <=> :b)` | `LIMIT :n` |
| Cloud Spanner | `COSINE_DISTANCE(@a, @b)` / `APPROX_COSINE_DISTANCE(...)` | `1 - COSINE_DISTANCE(...)` | `LIMIT @n` |
| SQLite + sqlite-vec | `vec_distance_cosine(:a, :b)` | `1 - vec_distance_cosine(...)` | `LIMIT :n` |

## Oracle `VECTOR_DISTANCE` & Intent Search

```python
from typing import Any
from sqlspec.service import SQLSpecAsyncService


class VectorSearchService(SQLSpecAsyncService):
    async def search_by_vector(
        self, query_embedding: list[float], similarity_threshold: float = 0.7, limit: int = 5
    ) -> list[dict[str, Any]]:
        sql = """
        SELECT id, title, description,
               1 - VECTOR_DISTANCE(embedding, :query_vector, COSINE) AS similarity_score
          FROM record
         WHERE 1 - VECTOR_DISTANCE(embedding, :query_vector, COSINE) > :threshold
         ORDER BY similarity_score DESC
         FETCH FIRST :limit ROWS ONLY
        """
        return await self.driver.select(
            sql, {"query_vector": query_embedding, "threshold": similarity_threshold, "limit": limit}
        )

    async def search_similar_intents(self, query_embedding: list[float], limit: int = 5) -> list[dict[str, Any]]:
        sql = """
        SELECT intent, phrase,
               1 - VECTOR_DISTANCE(embedding, :query_vector, COSINE) AS similarity,
               confidence_threshold
          FROM intent_exemplar
         ORDER BY similarity DESC
         FETCH FIRST :limit ROWS ONLY
        """
        return await self.driver.select(sql, {"query_vector": query_embedding, "limit": limit})
```

If the top exemplar's `similarity < confidence_threshold`, treat the intent as ambiguous and fall back or ask to clarify.

## Embedding Helper & SQL Cache

```python
import hashlib
from google import genai
from sqlspec.service import SQLSpecAsyncService


async def generate_embedding(client: genai.Client, model: str, text: str) -> list[float] | None:
    response = await client.aio.models.embed_content(model=model, contents=text)
    if not response.embeddings or not response.embeddings[0].values:
        return None
    return response.embeddings[0].values


class EmbeddingCacheService(SQLSpecAsyncService):
    async def get_embedding(self, text: str, model: str) -> list[float] | None:
        text_hash = hashlib.sha256(text.encode()).hexdigest()
        row = await self.driver.select_one_or_none(
            "SELECT embedding FROM embedding_cache WHERE text_hash = :hash AND model = :model",
            {"hash": text_hash, "model": model},
        )
        if not row:
            return None
        await self.driver.execute(
            "UPDATE embedding_cache SET hit_count = hit_count + 1, last_accessed = CURRENT_TIMESTAMP WHERE text_hash = :hash",
            {"hash": text_hash},
        )
        return list(row["embedding"]) if isinstance(row["embedding"], list) else None

    async def save_embedding(self, text: str, embedding: list[float], model: str) -> None:
        text_hash = hashlib.sha256(text.encode()).hexdigest()
        await self.driver.execute(
            "INSERT INTO embedding_cache (text_hash, embedding, model) VALUES (:hash, :emb, :model) "
            "ON CONFLICT (text_hash) DO NOTHING",
            {"hash": text_hash, "emb": embedding, "model": model},
        )
```

For OpenAI, swap `embed_content` with `openai.AsyncOpenAI().embeddings.create(...)` and read `.data[0].embedding`.

## Schema Sketch & Vertex AI Settings

```sql
CREATE TABLE record (id NUMBER GENERATED ALWAYS AS IDENTITY PRIMARY KEY, title VARCHAR2(255) NOT NULL, description CLOB, embedding VECTOR(768));
CREATE TABLE embedding_cache (text_hash VARCHAR2(64) PRIMARY KEY, embedding VECTOR(768) NOT NULL, model VARCHAR2(64) NOT NULL, hit_count NUMBER DEFAULT 0, last_accessed TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE intent_exemplar (id NUMBER GENERATED ALWAYS AS IDENTITY PRIMARY KEY, intent VARCHAR2(64) NOT NULL, phrase CLOB NOT NULL, embedding VECTOR(768) NOT NULL, confidence_threshold FLOAT DEFAULT 0.75);
```

Use `VECTOR(768)` for Vertex AI `gemini-embedding-001` or `VECTOR(1536)` for OpenAI `text-embedding-3-small`. Env-backed settings: `VERTEX_AI_PROJECT_ID`, `VERTEX_AI_LOCATION` (`"us-central1"`), `VERTEX_AI_API_KEY` / `GOOGLE_API_KEY`, `VERTEX_AI_EMBEDDING_MODEL`, `VERTEX_AI_CHAT_MODEL`, `VERTEX_AI_CACHE_TTL_SECONDS`.

## PostgreSQL & Spanner Search Dialects

SQLSpec probes `pg_extension` (`enable_pgvector`, `enable_pg_textsearch`, `enable_paradedb`) and promotes dialects using per-instance `_dispatch` overlays (`0.78.0`, no global `PostgresGenerator.TRANSFORMS` mutation):

- **`PGVector` (`dialect="pgvector"`)**: `<->` (L2), `<=>` (cosine), `<#>` (negative inner product), `<+>` (L1), `<~>` (Hamming), `<%>` (Jaccard). Builder equivalent: `sql.column("embedding").vector_distance(query_vector, metric="cosine")`.
- **`PGTextSearch` (`dialect="pg_textsearch"`)**: adds `<@>` BM25 ranking on top of `PGVector`.
- **`ParadeDB` (`dialect="paradedb"`)**: adds `@@@`, `&&&`, `|||`, `###` alongside `PGVector`.
- **Spanner (`sqlspec.dialects.spanner`)**: `Spanner` / `Spangres` AST expressions for vector distance, full-text search, and Property Graph queries (see [adapters.md](adapters.md)).
