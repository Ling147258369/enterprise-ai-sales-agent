from functools import lru_cache
from heapq import heappush, heapreplace
from typing import Protocol

import numpy as np
from bson.binary import Binary
from pymongo import ASCENDING, MongoClient
from pymongo.errors import PyMongoError

from app.core.exceptions import fail


class VectorStore(Protocol):
    def write(self, chunks, vectors): ...
    def clear(self, document_id, *, keep_version=None): ...
    def search(self, versions, profile, vector, top_k, threshold): ...
    def chunk(self, document_id, version, chunk_id): ...


@lru_cache(maxsize=4)
def mongo_collection(secret, database):
    client = MongoClient(secret, timeoutMS=8000, serverSelectionTimeoutMS=3000)
    return client[database]["document_chunks"]


class MongoVectorStore:
    """Persistent, profile-scoped chunks with exact cosine similarity over eligible rows."""

    def __init__(self, cfg):
        if not cfg.mongodb_url.get_secret_value():
            fail(503, "KNOWLEDGE_NOT_CONFIGURED", "请由管理员配置知识库连接")
        try:
            self.collection = mongo_collection(cfg.mongodb_url.get_secret_value(), cfg.mongodb_database)
        except (ValueError, PyMongoError):
            fail(503, "KNOWLEDGE_UNAVAILABLE", "知识库存储连接配置无效")

    def write(self, chunks, vectors):
        try:
            self.collection.create_index(
                [("document_id", ASCENDING), ("version", ASCENDING), ("profile", ASCENDING)],
                name="document_version_profile",
            )
            self.collection.insert_many(
                [{**chunk, "vector": Binary(vector.tobytes())} for chunk, vector in zip(chunks, vectors, strict=True)]
            )
        except PyMongoError:
            fail(503, "KNOWLEDGE_UNAVAILABLE", "知识库向量写入失败，请重试")

    def clear(self, document_id, *, keep_version=None):
        filters = {"document_id": document_id}
        if keep_version is not None:
            filters["version"] = {"$ne": keep_version}
        try:
            self.collection.delete_many(filters)
        except PyMongoError:
            fail(503, "KNOWLEDGE_UNAVAILABLE", "知识库向量清理失败，请重试")

    def search(self, versions, profile, vector, top_k, threshold):
        best = []
        try:
            # Batch the ACL-derived filter to bound the size of each Mongo command.
            allowed = list(versions.items())
            for offset in range(0, len(allowed), 200):
                criteria = [{"document_id": identity, "version": version}
                            for identity, version in allowed[offset:offset + 200]]
                query = {"profile": profile, "dimension": len(vector), "$or": criteria}
                with self.collection.find(query, max_time_ms=8000).batch_size(128) as rows:
                    for row in rows:
                        source = np.frombuffer(row.pop("vector"), dtype="<f4")
                        if source.shape != vector.shape or not np.isfinite(source).all():
                            fail(503, "INDEX_INVALID", "知识库向量损坏，请重新处理文档")
                        score = max(-1., min(1., float(source @ vector)))
                        if score < threshold:
                            continue
                        entry = (score, row["_id"], row)
                        if len(best) < top_k:
                            heappush(best, entry)
                        elif entry[:2] > best[0][:2]:
                            heapreplace(best, entry)
        except (PyMongoError, ValueError):
            fail(503, "KNOWLEDGE_UNAVAILABLE", "知识库向量检索失败")
        return [{**row, "score": score} for score, _, row in sorted(best, reverse=True)]

    def chunk(self, document_id, version, chunk_id):
        try:
            return self.collection.find_one(
                {"_id": chunk_id, "document_id": document_id, "version": version}, {"vector": 0}
            )
        except PyMongoError:
            fail(503, "KNOWLEDGE_UNAVAILABLE", "知识库片段暂不可用")
