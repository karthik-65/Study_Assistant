import os
import re
import time
import socket
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional
from urllib.parse import urlparse, urlunparse
from bson import ObjectId
from pymongo import MongoClient, ASCENDING, DESCENDING
from pymongo.errors import PyMongoError
from dotenv import load_dotenv


def is_local_mongo_listening(host: str = "127.0.0.1", port: int = 27017, timeout: float = 0.3) -> bool:
    """Quick socket check (<1ms) to verify if a local MongoDB instance is listening on port 27017."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(timeout)
        s.connect((host, port))
        s.close()
        return True
    except Exception:
        return False


_ACTIVE_MODE: Optional[str] = None
_CLIENT_CACHE: Dict[str, MongoClient] = {}


def set_active_mode(mode: Optional[str]):
    global _ACTIVE_MODE
    _ACTIVE_MODE = mode


def get_active_mode() -> str:
    global _ACTIVE_MODE
    if _ACTIVE_MODE:
        return _ACTIVE_MODE
    return detect_db_environment()


def is_cloud_deployment() -> bool:
    """Detect if application is running in a cloud deployment environment."""
    return any(os.getenv(var) for var in [
        "RENDER", "RAILWAY_ENVIRONMENT", "FLY_APP_NAME", "HEROKU_APP_ID",
        "AWS_EXECUTION_ENV", "K_SERVICE", "VERCEL"
    ]) or os.getenv("ENVIRONMENT", "").lower() in ("production", "prod") or os.getenv("NODE_ENV", "").lower() in ("production", "prod")


def _extract_host_from_uri(uri: str) -> str:
    """Extract primary hostname from a MongoDB URI."""
    try:
        parsed = urlparse(uri)
        if parsed.hostname:
            return parsed.hostname.lower()
        # Handle mongodb+srv or comma-separated replica set hosts
        without_scheme = uri.split("://", 1)[-1]
        authority = without_scheme.split("/", 1)[0].split("@")[-1]
        first_host = authority.split(",")[0].split(":")[0]
        return first_host.lower()
    except Exception:
        return ""


def detect_db_environment(force_mode: Optional[str] = None) -> str:
    """
    Automatically determine whether to use 'cloud' or 'local' MongoDB:
      1. If force_mode provided -> force_mode
      2. If running in a cloud deployment (Render, Railway, etc.) -> 'cloud'
      3. If MONGO_URI uses mongodb+srv:// or points to a cloud domain -> 'cloud'
      4. If MONGO_URI points to a local target (mongo, host.docker.internal, localhost, 127.0.0.1) -> 'local'
      5. If running locally and local MongoDB port 27017 is open -> 'local'
      6. Otherwise fallback to 'cloud'
    """
    if force_mode in ("cloud", "local"):
        return force_mode
    if is_cloud_deployment():
        return "cloud"

    env_uri = (os.getenv("MONGO_URI") or os.getenv("MONGODB_URI") or "").strip()
    if env_uri:
        lower_uri = env_uri.lower()
        if lower_uri.startswith("mongodb+srv://"):
            return "cloud"
        uri_host = _extract_host_from_uri(env_uri)
        if any(d in uri_host for d in ["mongodb.net", "mlab.com", "cosmos.azure.com", "docdb.amazonaws.com"]):
            return "cloud"
        if uri_host in ("mongo", "mongodb", "host.docker.internal", "localhost", "127.0.0.1"):
            return "local"

    if is_local_mongo_listening():
        return "local"
    return "cloud"


def load_app_env(force_mode: Optional[str] = None):
    """Automatically loads .env.cloud or .env.local based on environment."""
    if force_mode:
        set_active_mode(force_mode)

    backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    mode = get_active_mode()
    override_existing = bool(force_mode)

    target_file = ".env.cloud" if mode == "cloud" else ".env.local"
    target_path = os.path.join(backend_dir, target_file)
    if os.path.exists(target_path):
        load_dotenv(target_path, override=override_existing)
    else:
        fallback_file = ".env.local" if mode == "cloud" else ".env.cloud"
        fallback_path = os.path.join(backend_dir, fallback_file)
        if os.path.exists(fallback_path):
            load_dotenv(fallback_path, override=override_existing)


load_app_env()


def _mask_mongo_uri(uri: str) -> str:
    """Mask password inside MongoDB connection URI for safe diagnostics."""
    try:
        parsed = urlparse(uri)
        if parsed.password:
            netloc = parsed.netloc.replace(f":{parsed.password}@", ":****@")
            return urlunparse(parsed._replace(netloc=netloc))
        return uri
    except Exception:
        return "(configured)"


def _rewrite_docker_local_uri(uri: str) -> str:
    """Rewrite localhost/127.0.0.1 inside Docker to DOCKER_MONGO_HOST or host.docker.internal."""
    if not (os.path.exists("/.dockerenv") or os.getenv("RUNNING_IN_DOCKER")):
        return uri
    docker_host = os.getenv("DOCKER_MONGO_HOST", "mongo" if os.getenv("USE_DOCKER_MONGO") else "host.docker.internal")
    try:
        parsed = urlparse(uri)
        if parsed.hostname in ("localhost", "127.0.0.1"):
            port_part = f":{parsed.port}" if parsed.port else ""
            auth_part = ""
            if parsed.username:
                auth_part = parsed.username
                if parsed.password:
                    auth_part += f":{parsed.password}"
                auth_part += "@"
            new_netloc = f"{auth_part}{docker_host}{port_part}"
            return urlunparse(parsed._replace(netloc=new_netloc))
    except Exception:
        pass
    return uri


def resolve_db_config(force_mode: Optional[str] = None) -> Dict[str, Any]:
    """
    Resolve MongoDB configuration automatically based on active environment:
      - Automatically uses 'cloud' (loads .env.cloud) in cloud deployment or if local MongoDB is offline
      - Automatically uses 'local' (loads .env.local) if local MongoDB is running or configured
    """
    load_app_env(force_mode)
    mode = get_active_mode()

    uri = (
        os.getenv("MONGO_URI")
        or os.getenv("MONGODB_URI")
        or (os.getenv("DATABASE_URL") if (os.getenv("DATABASE_URL") or "").startswith("mongodb") else "")
        or "mongodb://localhost:27017"
    ).strip()

    if mode == "local":
        uri = _rewrite_docker_local_uri(uri)

    database = (os.getenv("MONGO_DB_NAME") or os.getenv("MONGODB_DATABASE") or "").strip()
    if not database:
        parsed_path = urlparse(uri).path.lstrip("/").split("?")[0]
        database = parsed_path or "study_assistant"

    host = _extract_host_from_uri(uri) or "localhost"
    parsed_port = None
    try:
        parsed_port = urlparse(uri).port
    except Exception:
        parsed_port = None

    tls_enabled = uri.lower().startswith("mongodb+srv://") or "tls=true" in uri.lower() or "ssl=true" in uri.lower()

    return {
        "mode": mode,
        "uri": uri,
        "uri_masked": _mask_mongo_uri(uri),
        "host": host,
        "port": parsed_port or (27017 if not uri.lower().startswith("mongodb+srv://") else "SRV"),
        "database": database,
        "tls_enabled": tls_enabled,
    }


def get_db_info(force_mode: Optional[str] = None) -> Dict[str, Any]:
    """Return current MongoDB configuration details with masked credentials for diagnostics."""
    cfg = resolve_db_config(force_mode)
    return {
        "mode": cfg["mode"],
        "host": cfg["host"],
        "port": cfg["port"],
        "database": cfg["database"],
        "uri_masked": cfg["uri_masked"],
        "tls_enabled": cfg["tls_enabled"],
    }


def _get_client(force_mode: Optional[str] = None) -> MongoClient:
    cfg = resolve_db_config(force_mode)
    uri = cfg["uri"]
    if uri not in _CLIENT_CACHE:
        _CLIENT_CACHE[uri] = MongoClient(
            uri,
            serverSelectionTimeoutMS=10000,
            connectTimeoutMS=10000,
            socketTimeoutMS=20000,
        )
    return _CLIENT_CACHE[uri]


def get_db(force_mode: Optional[str] = None):
    """Return the active PyMongo Database handle."""
    cfg = resolve_db_config(force_mode)
    try:
        client = _get_client(force_mode)
        return client[cfg["database"]]
    except PyMongoError as err:
        from fastapi import HTTPException
        mode = cfg["mode"].upper()
        raise HTTPException(
            status_code=500,
            detail=f"MongoDB connection error ({mode} environment): {err}. "
                   f"Please check your {mode} MONGO_URI (Host: {cfg['host']}, Database: {cfg['database']})."
        )


def test_connection(force_mode: Optional[str] = None) -> Dict[str, Any]:
    """Test connecting to the currently configured MongoDB database and return connection health status."""
    if force_mode:
        load_app_env(force_mode)
    info = get_db_info(force_mode)
    start = time.time()
    try:
        client = _get_client(force_mode)
        client.admin.command("ping")
        server_info = client.server_info()
        version = server_info.get("version", "unknown")
        db = client[info["database"]]
        collections = db.list_collection_names()
        latency_ms = round((time.time() - start) * 1000, 2)
        return {
            "status": "connected",
            "latency_ms": latency_ms,
            "version": version,
            "collections": collections,
            "config": info,
        }
    except Exception as err:
        latency_ms = round((time.time() - start) * 1000, 2)
        return {
            "status": "error",
            "latency_ms": latency_ms,
            "error": str(err),
            "config": info,
        }


def init_db():
    """Initialize MongoDB connection and create required collection indexes."""
    cfg = resolve_db_config()
    mode = cfg["mode"]
    db_name = cfg["database"]
    print(f"[DATABASE] Initializing MongoDB in '{mode.upper()}' environment (Host: {cfg['host']}, Database: '{db_name}')...")

    try:
        client = _get_client()
        client.admin.command("ping")
        db = client[db_name]

        # Users collection indexes
        db.users.create_index([("email", ASCENDING)], unique=True)
        db.users.create_index([("username", ASCENDING)], unique=True)

        # Documents collection indexes
        db.documents.create_index([("user_id", ASCENDING), ("filename", ASCENDING)])

        # Document chunks & vector embeddings collection indexes
        db.document_chunks.create_index([("filename", ASCENDING), ("chunk_index", ASCENDING)])
        db.document_chunks.create_index([("filename", ASCENDING), ("page_num", ASCENDING)])
        db.document_chunks.create_index([("user_id", ASCENDING), ("filename", ASCENDING)])

        # Open chat sessions collection indexes
        db.open_chat_sessions.create_index([("session_id", ASCENDING)], unique=True)
        db.open_chat_sessions.create_index([("user_id", ASCENDING)])

        # Chat messages collection indexes
        db.chat_messages.create_index([("id", ASCENDING)], unique=True)
        db.chat_messages.create_index([("user_id", ASCENDING), ("doc_key", ASCENDING)])

        print(f"[DATABASE] MongoDB successfully connected and initialized on database '{db_name}' in '{mode.upper()}' environment.")
    except Exception as err:
        print(f"[DATABASE ERROR] MongoDB connection failed in '{mode.upper()}' environment: {err}")
        if mode == "local":
            print(f"[DATABASE HINT] Local MongoDB is not responding at {cfg['uri_masked']}.")
            print("[DATABASE HINT] -> Start local MongoDB (or run: docker compose up -d mongo), or verify backend/.env.local.")
        else:
            print(f"[DATABASE HINT] Cloud MongoDB connection failed at {cfg['uri_masked']}.")
            print("[DATABASE HINT] -> Verify MONGO_URI credentials and Network Access (0.0.0.0/0) in backend/.env.cloud.")


def _norm_user_id(user_id: Optional[Any]) -> Optional[str]:
    return str(user_id) if user_id is not None else None


def _user_filter(user_id: Optional[Any]) -> Dict[str, Any]:
    """Strictly scope queries to the given user_id (never mixing shared/other users' records)."""
    uid = _norm_user_id(user_id)
    return {"user_id": uid}


# ----------------- User Management Functions -----------------

def _format_user_doc(doc: Optional[Dict[str, Any]], include_password: bool = False) -> Optional[Dict[str, Any]]:
    if not doc:
        return None
    formatted = {
        "id": str(doc["_id"]),
        "username": doc["username"],
        "email": doc["email"],
        "created_at": str(doc.get("created_at", "")),
    }
    if include_password:
        formatted["password_hash"] = doc.get("password_hash", "")
    return formatted


def create_user_db(username: str, email: str, password_hash: str) -> Optional[Dict[str, Any]]:
    db = get_db()
    now = datetime.now(timezone.utc)
    payload = {
        "username": username,
        "email": email,
        "password_hash": password_hash,
        "created_at": now,
    }
    res = db.users.insert_one(payload)
    payload["_id"] = res.inserted_id
    return _format_user_doc(payload, include_password=False)


def get_user_by_email_db(email: str) -> Optional[Dict[str, Any]]:
    db = get_db()
    doc = db.users.find_one({"email": email})
    return _format_user_doc(doc, include_password=True)


def get_user_by_username_db(username: str) -> Optional[Dict[str, Any]]:
    db = get_db()
    doc = db.users.find_one({"username": username})
    return _format_user_doc(doc, include_password=True)


def get_user_by_id_db(user_id: Any) -> Optional[Dict[str, Any]]:
    db = get_db()
    uid_str = str(user_id)
    doc = None
    if ObjectId.is_valid(uid_str):
        doc = db.users.find_one({"_id": ObjectId(uid_str)})
    if not doc:
        doc = db.users.find_one({"_id": user_id})
    return _format_user_doc(doc, include_password=False)


# ----------------- Document Storage Functions -----------------

def save_document_db(
    filename: str,
    subject: str,
    total_pages: int,
    chunks: Any = 0,
    user_id: Optional[Any] = None,
    file_hash: Optional[str] = None,
):
    """Save lightweight document metadata (chunks and vectors live exclusively in document_chunks)."""
    db = get_db()
    uid = _norm_user_id(user_id)
    now = datetime.now(timezone.utc)
    chunks_count = len(chunks) if isinstance(chunks, list) else int(chunks or 0)
    update_fields: Dict[str, Any] = {
        "filename": filename,
        "user_id": uid,
        "subject": subject,
        "total_pages": total_pages,
        "chunks_count": chunks_count,
        "created_at": now,
    }
    if file_hash is not None:
        update_fields["file_hash"] = file_hash

    db.documents.update_one(
        {"filename": filename, "user_id": uid},
        {
            "$set": update_fields,
            "$unset": {"chunks": ""},
        },
        upsert=True,
    )


def get_document_by_filename_db(filename: str, user_id: Optional[Any] = None) -> Optional[Dict[str, Any]]:
    """Fetch metadata for a single document (excluding any legacy chunks array)."""
    db = get_db()
    query = {"filename": filename, **_user_filter(user_id)}
    d = db.documents.find_one(query, {"chunks": 0})
    if not d:
        return None
    return {
        "doc_id": d["filename"],
        "title": d["filename"],
        "subject": d.get("subject", "General"),
        "totalPages": d.get("total_pages", 1),
        "chunks_count": d.get("chunks_count", 0),
        "file_hash": d.get("file_hash"),
    }


def get_all_documents_db(user_id: Optional[Any] = None) -> List[Dict[str, Any]]:
    """Fetch lightweight document metadata only (projected without chunks payload)."""
    db = get_db()
    cursor = db.documents.find(_user_filter(user_id), {"chunks": 0}).sort("created_at", DESCENDING)
    docs = []
    for d in cursor:
        docs.append({
            "doc_id": d["filename"],
            "title": d["filename"],
            "subject": d.get("subject"),
            "totalPages": d.get("total_pages", 1),
            "chunks_count": d.get("chunks_count", 0),
            "file_hash": d.get("file_hash"),
        })
    return docs


def delete_document_db(filename: str, user_id: Optional[Any] = None):
    db = get_db()
    uf = _user_filter(user_id)
    doc_query = {"filename": filename, **uf}
    msg_query = {"doc_key": filename, **uf}
    db.documents.delete_many(doc_query)
    db.document_chunks.delete_many(doc_query)
    db.chat_messages.delete_many(msg_query)


def save_document_chunks_db(filename: str, chunks: List[Dict[str, Any]], user_id: Optional[Any] = None):
    """Save document chunks with vector embeddings directly into MongoDB."""
    db = get_db()
    uid = _norm_user_id(user_id)
    db.document_chunks.delete_many({"filename": filename, **_user_filter(user_id)})

    now = datetime.now(timezone.utc)
    records = []
    for idx, c in enumerate(chunks):
        text = c.get("text", "")
        records.append({
            "user_id": uid,
            "filename": filename,
            "chunk_index": idx,
            "page_num": c.get("page", 1),
            "chunk_text": text,
            "word_count": c.get("word_count", len(text.split())),
            "embedding": c.get("embedding"),
            "created_at": now,
        })
    if records:
        db.document_chunks.insert_many(records)


def get_document_chunks_from_db(filename: str, user_id: Optional[Any] = None) -> List[Dict[str, Any]]:
    """Retrieve all chunks of a document in page order (for full document summarization)."""
    db = get_db()
    query = {"filename": filename, **_user_filter(user_id)}
    cursor = db.document_chunks.find(query).sort([("page_num", ASCENDING), ("chunk_index", ASCENDING)])
    return [
        {
            "chunk_index": d["chunk_index"],
            "page": d.get("page_num", 1),
            "text": d["chunk_text"],
            "word_count": d.get("word_count", 0),
        }
        for d in cursor
    ]


def get_all_chunks_with_embeddings_db(filename: Optional[str] = None, user_id: Optional[Any] = None) -> List[Dict[str, Any]]:
    """Retrieve chunks along with their stored vector embeddings from MongoDB."""
    db = get_db()
    query: Dict[str, Any] = {"embedding": {"$ne": None}, **_user_filter(user_id)}
    if filename and filename != "all":
        query["filename"] = filename

    cursor = db.document_chunks.find(query).sort([("filename", ASCENDING), ("chunk_index", ASCENDING)])
    results = []
    for d in cursor:
        emb = d.get("embedding")
        if emb:
            results.append({
                "id": str(d["_id"]),
                "user_id": d.get("user_id"),
                "filename": d["filename"],
                "chunk_index": d["chunk_index"],
                "page": d.get("page_num", 1),
                "text": d["chunk_text"],
                "word_count": d.get("word_count", 0),
                "embedding": emb,
            })
    return results


def keyword_search_chunks_db(
    keywords: List[str],
    filename: Optional[str] = None,
    user_id: Optional[Any] = None,
    limit: int = 8,
) -> List[Dict[str, Any]]:
    """Fallback keyword search directly against MongoDB document_chunks when embeddings are unavailable."""
    clean_terms = [re.escape(k.strip()) for k in keywords if k and len(k.strip()) > 1]
    if not clean_terms:
        return []

    db = get_db()
    pattern = "|".join(clean_terms[:10])
    query: Dict[str, Any] = {
        "chunk_text": {"$regex": pattern, "$options": "i"},
        **_user_filter(user_id),
    }
    if filename and filename != "all":
        query["filename"] = filename

    cursor = db.document_chunks.find(query, {"embedding": 0}).limit(limit * 3)
    scored = []
    lower_terms = [k.strip().lower() for k in keywords if k and len(k.strip()) > 1]
    for d in cursor:
        txt = d.get("chunk_text", "")
        txt_lower = txt.lower()
        hits = sum(1 for t in lower_terms if t in txt_lower)
        score = min(1.0, hits / max(1, len(lower_terms)))
        scored.append((
            score,
            {
                "id": str(d["_id"]),
                "user_id": d.get("user_id"),
                "filename": d["filename"],
                "chunk_index": d["chunk_index"],
                "page": d.get("page_num", 1),
                "text": txt,
                "word_count": d.get("word_count", 0),
            },
        ))

    scored.sort(key=lambda item: item[0], reverse=True)
    return [item[1] for item in scored[:limit]]


# ----------------- Open Chat Sessions Functions -----------------

def save_open_chat_session_db(session_id: str, title: str, user_id: Optional[Any] = None):
    db = get_db()
    uid = _norm_user_id(user_id)
    now = datetime.now(timezone.utc)
    db.open_chat_sessions.update_one(
        {"session_id": session_id, "user_id": uid},
        {
            "$set": {
                "user_id": uid,
                "title": title,
                "updated_at": now,
            },
            "$setOnInsert": {
                "session_id": session_id,
                "created_at": now,
            },
        },
        upsert=True,
    )


def get_open_chat_sessions_db(user_id: Optional[Any] = None) -> List[Dict[str, Any]]:
    db = get_db()
    uf = _user_filter(user_id)
    sessions_docs = list(db.open_chat_sessions.find(uf).sort("updated_at", DESCENDING))
    if not sessions_docs:
        return []

    session_ids = [s["session_id"] for s in sessions_docs]
    counts_cursor = db.chat_messages.aggregate([
        {"$match": {"doc_key": {"$in": session_ids}, **uf}},
        {"$group": {"_id": "$doc_key", "count": {"$sum": 1}}},
    ])
    counts_map = {row["_id"]: row["count"] for row in counts_cursor}

    sessions = []
    for s in sessions_docs:
        sid = s["session_id"]
        sessions.append({
            "session_id": sid,
            "title": s["title"],
            "created_at": str(s.get("created_at", "")),
            "updated_at": str(s.get("updated_at", "")),
            "msg_count": counts_map.get(sid, 0),
        })
    return sessions


def delete_open_chat_session_db(session_id: str, user_id: Optional[Any] = None):
    db = get_db()
    uf = _user_filter(user_id)
    db.open_chat_sessions.delete_many({"session_id": session_id, **uf})
    db.chat_messages.delete_many({"doc_key": session_id, **uf})


# ----------------- Chat Messages Functions -----------------

def save_message_db(
    msg_id: str,
    doc_key: str,
    sender: str,
    text: str,
    sources: List[Dict[str, Any]] = None,
    msg_type: str = None,
    file_data: Dict[str, Any] = None,
    user_id: Optional[Any] = None
):
    db = get_db()
    uid = _norm_user_id(user_id)
    now = datetime.now(timezone.utc)
    db.chat_messages.update_one(
        {"id": msg_id, "user_id": uid},
        {
            "$set": {
                "user_id": uid,
                "doc_key": doc_key,
                "sender": sender,
                "text": text,
                "sources": sources if sources is not None else [],
                "msg_type": msg_type,
                "file_data": file_data,
            },
            "$setOnInsert": {
                "id": msg_id,
                "timestamp": now,
            },
        },
        upsert=True,
    )


def get_messages_db(doc_key: str, user_id: Optional[Any] = None) -> List[Dict[str, Any]]:
    db = get_db()
    query = {"doc_key": doc_key, **_user_filter(user_id)}
    cursor = db.chat_messages.find(query).sort("timestamp", ASCENDING)
    messages = []
    for d in cursor:
        messages.append({
            "id": d["id"],
            "sender": d["sender"],
            "text": d["text"],
            "sources": d.get("sources") or [],
            "type": d.get("msg_type"),
            "fileData": d.get("file_data"),
            "timestamp": str(d.get("timestamp", "")),
        })
    return messages


def clear_messages_db(doc_key: str, user_id: Optional[Any] = None):
    db = get_db()
    db.chat_messages.delete_many({"doc_key": doc_key, **_user_filter(user_id)})


if __name__ == "__main__":
    print("=" * 65)
    print("AI Study Assistant - MongoDB Database Connection Inspector")
    print("=" * 65)
    res = test_connection()
    cfg = res["config"]
    print(f"Active Environment : {cfg['mode'].upper()} (Auto-detected)")
    print(f"URI                : {cfg['uri_masked']}")
    print(f"Host               : {cfg['host']}")
    print(f"Database           : {cfg['database']}")
    print(f"TLS Enabled        : {cfg['tls_enabled']}")
    print("-" * 65)
    if res["status"] == "connected":
        print(f"STATUS             : SUCCESS (Connected in {res['latency_ms']} ms)")
        print(f"Server Version     : {res['version']}")
        cols = res.get("collections", [])
        print(f"Existing Collections: {', '.join(cols) if cols else '(none - run init_db)'}")
    else:
        print(f"STATUS             : FAILED ({res['error']})")
    print("=" * 65)
