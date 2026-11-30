from app.ai.tracing import span
import json
import re
import subprocess
import sys
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from time import monotonic
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import DomainError, fail
from app.db import utcnow
from app.models import KnowledgeDocument
from app.services import serialize, transaction
from .providers import Models
from .vector_store import MongoVectorStore

MAX_FILE_BYTES = 10 * 1024 * 1024
PARSE_ERRORS = {
    "OCR_REQUIRED": "PDF 没有可提取文本，需要 OCR",
    "ENCRYPTED_PDF": "暂不支持加密 PDF",
    "PAGE_LIMIT": "PDF 超出 200 页限制",
    "TEXT_LIMIT": "提取文本超出长度限制",
    "INVALID_TEXT": "文本包含无效控制字符",
    "EMPTY_TEXT": "文件没有有效文本",
    "PARSE_FAILED": "无法解析文档，请检查文件内容和文本编码",
}


class LocalFiles:
    def __init__(self, root):
        self.root = root.resolve() / "uploads"

    def path(self, identity):
        return self.root / str(UUID(identity))

    def save(self, identity, data):
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            with self.path(identity).open("xb") as target:
                target.write(data)
        except OSError:
            fail(503, "FILE_UNAVAILABLE", "原始文件存储暂不可用")

    def remove(self, identity):
        try:
            self.path(identity).unlink(missing_ok=True)
        except OSError:
            fail(503, "FILE_UNAVAILABLE", "原始文件清理失败，请重试")


def file_kind(name, data):
    if (not name or len(name) > 240 or name in {".", ".."} or name != name.strip()
            or any(char in '/\\:<>|?*"' or ord(char) < 32 or ord(char) == 127 for char in name)):
        fail(422, "INVALID_FILENAME", "文件名包含无效字符")
    kind = Path(name).suffix.lower().removeprefix(".")
    if len(data) > MAX_FILE_BYTES:
        fail(413, "UPLOAD_TOO_LARGE", "文件不能超过 10 MiB")
    if kind == "pdf" and re.match(rb"%PDF-\d[.]\d", data):
        return kind
    if kind in {"md", "txt"} and not data.startswith(b"%PDF-"):
        try:
            text = data.decode("utf-8-sig")
            if all(ord(char) >= 32 or char in "\r\n\t\f" for char in text):
                return kind
        except UnicodeError:
            pass
    fail(415, "UNSUPPORTED_FILE", "请选择有效的 PDF、UTF-8 Markdown 或 TXT 文件")


def parse_in_process(path, kind):
    # Pass only runtime variables needed to start Python. No model/database credentials reach the parser.
    import os

    environment = {key: value for key, value in os.environ.items()
                   if key.upper() in {"SYSTEMROOT", "WINDIR", "TEMP", "TMP", "LANG", "LC_ALL"}}
    try:
        result = subprocess.run(
            [sys.executable, "-I", str(Path(__file__).with_name("parse_file.py")), str(path), kind],
            timeout=18, capture_output=True, check=True, env=environment,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        parsed = json.loads(result.stdout)
    except subprocess.TimeoutExpired:
        fail(422, "PARSE_TIMEOUT", "文件解析超时")
    except (OSError, subprocess.CalledProcessError, ValueError):
        fail(422, "PARSE_FAILED", PARSE_ERRORS["PARSE_FAILED"])
    if "error" in parsed:
        fail(422, parsed["error"], PARSE_ERRORS[parsed["error"]])
    return parsed["blocks"]


def split_text(blocks, cfg):
    # One Unicode character uses at most four UTF-8 bytes, the conservative token bound.
    size = min(cfg.rag_chunk_chars, cfg.embedding_context_tokens // 4)
    overlap = min(cfg.rag_overlap_chars, size // 4)
    pieces = []
    for block in blocks:
        cleaned = re.sub(r"[\t ]+", " ", block["text"].replace("\x00", "")).strip()
        while cleaned:
            end = min(size, len(cleaned))
            if end < len(cleaned):
                for pattern in (r"\n\s*\n", r"[。！？.!?；;\n]", r"\s"):
                    points = list(re.finditer(pattern, cleaned[end // 2:end]))
                    if points:
                        end = end // 2 + points[-1].end()
                        break
            pieces.append({**block, "text": cleaned[:end].strip()})
            if len(pieces) > 1000:
                fail(422, "CHUNK_LIMIT", "文档分块数量超限，请拆分文件后重试")
            if end == len(cleaned):
                break
            cleaned = cleaned[end - overlap:].lstrip()
    return pieces


def visibility_for(actor):
    if actor.role == "admin":
        return ("company", "managers", "admin")
    return ("company", "managers") if actor.role == "manager" else ("company",)


def eligible_documents(actor):
    return select(KnowledgeDocument).where(
        KnowledgeDocument.status == "ready", KnowledgeDocument.visibility.in_(visibility_for(actor))
    )


def document_view(row):
    data = serialize(row)
    data["processing_expired"] = row.status == "processing" and bool(row.lease_until and row.lease_until <= utcnow())
    for field in ("lease_until", "embedding_profile", "archived_at"):
        data.pop(field, None)
    return data


def chunk_view(row):
    return {
        "document_id": row["document_id"], "chunk_id": row["_id"], "name": row["name"],
        "content_version": row["version"], "page": row["page"], "section": row["section"],
        "chunk_index": row["chunk_index"], "excerpt": row["text"],
        **({"score": round(row["score"], 6)} if "score" in row else {}),
    }


class Knowledge:
    def __init__(self, db, cfg, *, vector_store=None, models=None):
        self.db, self.cfg = db, cfg
        self.files = LocalFiles(cfg.knowledge_root)
        self._store = vector_store
        self.models = models or Models(cfg)

    @property
    def store(self):
        if self._store is None:
            self._store = MongoVectorStore(self.cfg)
        return self._store

    def upload(self, actor, name, data, visibility):
        kind = file_kind(name, data)
        checksum = sha256(data).hexdigest()
        if self.db.scalar(select(KnowledgeDocument.id).where(KnowledgeDocument.sha256 == checksum)):
            fail(409, "DUPLICATE_DOCUMENT", "同内容文档已存在，请检查文档列表")
        identity = str(uuid4())
        row = KnowledgeDocument(id=identity, name=name, file_type=kind, size_bytes=len(data), sha256=checksum,
                                uploaded_by=actor.id, visibility=visibility, status="uploaded")
        try:
            self.files.save(identity, data)
            self.db.add(row)
            authorized = self.db.info.get("authorize_write")
            if authorized:
                authorized()
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
            self.files.remove(identity)
            fail(409, "DUPLICATE_DOCUMENT", "同内容文档已存在，请检查文档列表")
        except Exception:
            self.db.rollback()
            self.files.remove(identity)
            raise
        return document_view(row)

    def _row(self, identity, lock=False):
        query = select(KnowledgeDocument).where(KnowledgeDocument.id == identity)
        if lock:
            query = query.with_for_update()
        row = self.db.scalar(query.execution_options(populate_existing=True))
        if row is None:
            fail(404, "NOT_FOUND", "文档不存在或不可访问")
        return row

    def schedule(self, identity, expected):
        def operation():
            row = self._row(identity, True)
            if row.version != expected:
                fail(409, "VERSION_CONFLICT", "文档已更新，请刷新")
            if row.status in {"archived", "deleting"}:
                fail(409, "DOCUMENT_INACTIVE", "归档或清理中的文档无法重新处理")
            if row.status == "processing" and row.lease_until and row.lease_until > utcnow():
                fail(409, "DOCUMENT_BUSY", "文档正在处理")
            row.status, row.lease_until = "uploaded", None
            row.error_code = row.error_message = None
            return row
        return document_view(transaction(self.db, operation))

    def process(self, identity):
        row = self._row(identity, True)
        if row.status != "uploaded":
            self.db.rollback()
            return
        row.status = "processing"
        row.lease_until = utcnow() + timedelta(minutes=10)
        row.content_version += 1
        generation = row.content_version
        kind, name = row.file_type, row.name
        self.db.commit()
        deadline = monotonic() + 540
        try:
            blocks = parse_in_process(self.files.path(identity), kind)
            pieces = split_text(blocks, self.cfg)
            if not pieces:
                fail(422, "EMPTY_TEXT", PARSE_ERRORS["EMPTY_TEXT"])
            profile = self.models.embedding_profile
            vectors = []
            for i in range(0, len(pieces), 32):
                if monotonic() >= deadline:
                    fail(504, "DOCUMENT_TIMEOUT", "文档处理超时，请拆分后重试")
                vectors.extend(self.models.embed([item["text"] for item in pieces[i:i + 32]]))
            rows = [
                {**item, "_id": str(uuid4()), "document_id": identity, "name": name, "version": generation,
                 "profile": profile, "chunk_index": i, "embedding_model": self.cfg.embedding_model,
                 "dimension": self.cfg.embedding_dimension}
                for i, item in enumerate(pieces)
            ]
            row = self._row(identity, True)
            if row.status != "processing" or row.content_version != generation:
                self.db.rollback()
                return
            self.store.clear(identity)
            self.store.write(rows, vectors)
            row.status, row.lease_until, row.chunk_count = "ready", None, len(rows)
            row.embedding_profile = profile
            row.embedding_model = self.cfg.embedding_model
            row.embedding_dimension = self.cfg.embedding_dimension
            self.db.commit()
        except Exception as exc:
            self.db.rollback()
            row = self.db.scalar(select(KnowledgeDocument).where(KnowledgeDocument.id == identity).with_for_update()
                                 .execution_options(populate_existing=True))
            if row and row.status == "processing" and row.content_version == generation:
                row.status, row.lease_until, row.chunk_count = "failed", None, 0
                row.error_code, row.error_message = (
                    (exc.code, exc.message) if isinstance(exc, DomainError)
                    else ("DOCUMENT_FAILED", "处理失败，请稍后重试")
                )
                self.db.commit()
            else:
                self.db.rollback()

    def archive(self, identity, expected):
        def operation():
            row = self._row(identity, True)
            if row.version != expected:
                fail(409, "VERSION_CONFLICT", "文档已更新，请刷新")
            if row.status == "deleting":
                fail(409, "DOCUMENT_INACTIVE", "文档清理中")
            row.status, row.archived_at, row.lease_until = "archived", utcnow(), None
            return row
        return document_view(transaction(self.db, operation))

    def delete(self, identity, expected):
        def mark():
            row = self._row(identity, True)
            if row.version != expected:
                fail(409, "VERSION_CONFLICT", "文档已更新，请刷新")
            if row.status not in {"archived", "deleting"}:
                fail(409, "DOCUMENT_NOT_ARCHIVED", "请先归档文档再删除")
            row.status = "deleting"
        transaction(self.db, mark)

        def cleanup():
            row = self._row(identity, True)
            # content_version > 0 may include an interrupted write; deletion is idempotent.
            if row.content_version:
                self.store.clear(identity)
            self.files.remove(identity)
            self.db.delete(row)
        transaction(self.db, cleanup)

    def search(self, actor, query, top_k=None, *, document_id=None):
        with span("rag", "knowledge_search", top_k=top_k or self.cfg.rag_top_k,
                  embedding_model=self.cfg.embedding_model, query_bytes=len(query.encode())) as trace:
            profile = self.models.embedding_profile
            criteria = eligible_documents(actor).where(KnowledgeDocument.embedding_profile == profile)
            if document_id:
                criteria = criteria.where(KnowledgeDocument.id == document_id)
            criteria = criteria.with_only_columns(KnowledgeDocument.id, KnowledgeDocument.content_version)
            versions = dict(self.db.execute(criteria).all())
            if not versions:
                return []
            vector = self.models.embed([query])[0]
            with span("rag_phase", "vector_search"):
                hits = self.store.search(versions, profile, vector, top_k or self.cfg.rag_top_k,
                                         self.cfg.rag_score_threshold)
            if not hits:
                return []
            ids = {item["document_id"] for item in hits}
            current = dict(self.db.execute(criteria.where(KnowledgeDocument.id.in_(ids))).all())
            result = [chunk_view(item) for item in hits if current.get(item["document_id"]) == item["version"]]
            trace.update(document_ids=sorted({item["document_id"] for item in result}),
                         chunk_ids=[item["chunk_id"] for item in result])
            return result

    def source(self, actor, identity, version, chunk_id):
        row = self.db.scalar(eligible_documents(actor).where(KnowledgeDocument.id == identity)
                             .execution_options(populate_existing=True))
        if not row:
            fail(404, "NOT_FOUND", "引用不存在或不可访问")
        if row.content_version != version:
            fail(410, "SOURCE_EXPIRED", "引用版本已变更，请重新检索")
        chunk = self.store.chunk(identity, version, chunk_id)
        if not chunk:
            fail(404, "NOT_FOUND", "引用不存在或不可访问")
        return chunk_view(chunk)
