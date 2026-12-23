import os
import re
import json
import math
import hashlib
from typing import List, Dict, Any, Optional, Tuple

from langchain_core.documents import Document
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.messages import SystemMessage, HumanMessage
from langchain_google_genai import ChatGoogleGenerativeAI
try:
    from langchain_google_genai import GoogleGenerativeAIEmbeddings
except ImportError:
    GoogleGenerativeAIEmbeddings = None

try:
    import chromadb
except ImportError:
    chromadb = None

from app.pdf_processor import DocumentProcessor
from app.db import (
    get_all_documents_db,
    save_document_chunks_db,
    get_document_chunks_from_db,
    get_all_chunks_with_embeddings_db,
    delete_document_db,
    load_app_env
)

load_app_env()

CHROMA_DATA_DIR = os.getenv("CHROMA_PERSIST_DIR", "").strip() or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "chroma_db")

STOPWORDS = {
    'what', 'is', 'are', 'was', 'were', 'a', 'an', 'the', 'how', 'why', 'who', 'where', 'when', 'which',
    'can', 'you', 'tell', 'me', 'about', 'of', 'in', 'on', 'at', 'to', 'for', 'with', 'by', 'from', 'and',
    'or', 'do', 'does', 'did', 'be', 'explain', 'describe', 'define', 'summarize', 'find', 'give', 'list',
    'please', 'show', 'write', 'detail', 'details', 'here', 'there', 'this', 'that', 'it', 'its', 'these',
    'those', 'document', 'doc', 'pdf', 'file', 'content', 'mentioned', 'given', 'used'
}


def _extract_llm_text(res: Any) -> str:
    """Normalize LangChain/Gemini response content (str or list of content blocks) into a plain string."""
    content = res.content if hasattr(res, "content") else res
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                if isinstance(item.get("text"), str):
                    parts.append(item["text"])
                elif isinstance(item.get("content"), str):
                    parts.append(item["content"])
        return "".join(parts)
    return str(content) if content is not None else ""


class EmbeddingManager:
    """Manages dense vector embeddings using Google Generative AI with a deterministic fallback."""
    def __init__(self, api_key: str):
        self.api_key = api_key
        self.client = None
        if api_key and api_key not in ["your_gemini_api_key_here", "your_openai_api_key_here"] and GoogleGenerativeAIEmbeddings:
            try:
                self.client = GoogleGenerativeAIEmbeddings(
                    model="models/text-embedding-004",
                    google_api_key=api_key
                )
            except Exception as e:
                print(f"[EMBEDDINGS INIT NOTICE] Google Generative AI Embeddings fallback active: {e}")

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        if not texts:
            return []
        if self.client:
            try:
                return self.client.embed_documents(texts)
            except Exception as e:
                print(f"[EMBEDDINGS API NOTICE] Online embedding failed ({e}); using deterministic vector generator.")
        return [self._generate_dense_vector(t) for t in texts]

    def embed_query(self, text: str) -> List[float]:
        if not text:
            return [0.0] * 768
        if self.client:
            try:
                return self.client.embed_query(text)
            except Exception as e:
                print(f"[EMBEDDINGS API NOTICE] Online query embedding failed ({e}); using deterministic vector generator.")
        return self._generate_dense_vector(text)

    def _generate_dense_vector(self, text: str, dim: int = 768) -> List[float]:
        """High-entropy deterministic semantic hash projection (768-dim) normalized to a unit sphere."""
        words = re.findall(r'\b\w+\b', text.lower())
        vec = [0.0] * dim
        if not words:
            return vec

        for idx, word in enumerate(words):
            h1 = int(hashlib.md5(word.encode()).hexdigest(), 16)
            h2 = int(hashlib.sha256(word.encode()).hexdigest(), 16)
            pos1 = h1 % dim
            pos2 = h2 % dim
            sign1 = 1.0 if (h1 & 1) else -1.0
            sign2 = 1.0 if (h2 & 1) else -1.0
            weight = 1.0 / (1.0 + math.log1p(idx))
            vec[pos1] += sign1 * weight
            vec[pos2] += sign2 * weight

        norm = math.sqrt(sum(x * x for x in vec))
        if norm > 0:
            vec = [x / norm for x in vec]
        return vec


def cosine_similarity(v1: List[float], v2: List[float]) -> float:
    """Computes cosine similarity between two unit or non-unit vectors."""
    if not v1 or not v2 or len(v1) != len(v2):
        return 0.0
    dot = sum(a * b for a, b in zip(v1, v2))
    norm1 = math.sqrt(sum(a * a for a in v1))
    norm2 = math.sqrt(sum(b * b for b in v2))
    if norm1 == 0 or norm2 == 0:
        return 0.0
    return max(0.0, min(1.0, dot / (norm1 * norm2)))


class ChromaVectorDB:
    """
    ChromaDB Vector Database Index Manager.
    Supports Docker persistent storage and ephemeral runtime (/tmp on Render free tier).
    Enforces user & document isolation in vector metadata.
    """
    def __init__(self, persist_directory: str = CHROMA_DATA_DIR):
        self.persist_directory = persist_directory
        self.client = None
        self.collection = None

        chroma_host = os.getenv("CHROMA_HOST", "").strip()
        chroma_port = os.getenv("CHROMA_PORT", "").strip()

        if chromadb:
            try:
                if chroma_host and chroma_port:
                    print(f"[CHROMADB] Connecting to remote ChromaDB at {chroma_host}:{chroma_port}...")
                    self.client = chromadb.HttpClient(host=chroma_host, port=int(chroma_port))
                else:
                    try:
                        os.makedirs(self.persist_directory, exist_ok=True)
                    except Exception:
                        self.persist_directory = "/tmp/chroma_db"
                        os.makedirs(self.persist_directory, exist_ok=True)
                    self.client = chromadb.PersistentClient(path=self.persist_directory)

                self.collection = self.client.get_or_create_collection(
                    name="study_assistant_embeddings",
                    metadata={"hnsw:space": "cosine"}
                )
                print(f"[CHROMADB] ChromaDB collection ready (path: '{self.persist_directory}'). Vector count: {self.collection.count()}")
            except Exception as e:
                print(f"[CHROMADB NOTICE] Initialization failed ({e}). System will use durable MongoDB vector store.")
        else:
            print("[CHROMADB NOTICE] 'chromadb' not installed. System will use durable MongoDB vector store.")

    @property
    def is_available(self) -> bool:
        return self.collection is not None

    def add_chunks(
        self,
        filename: str,
        chunks_data: List[Dict[str, Any]],
        embeddings: List[List[float]],
        user_id: Optional[int] = None
    ):
        """Adds document chunks with user_id and document_id isolation into ChromaDB."""
        if not self.is_available:
            return

        ids = []
        documents = []
        metadatas = []
        valid_embeddings = []
        user_id_str = str(user_id) if user_id is not None else "shared"
        document_id = f"doc_{user_id_str}_{filename}"

        for idx, (chunk, emb) in enumerate(zip(chunks_data, embeddings)):
            chunk_id = f"{user_id_str}_{filename}_c{idx}"
            ids.append(chunk_id)
            documents.append(chunk.get("text", ""))
            metadatas.append({
                "user_id": user_id_str,
                "document_id": document_id,
                "filename": str(filename),
                "title": str(filename),
                "page": int(chunk.get("page", 1)),
                "chunk_index": int(idx),
                "word_count": int(chunk.get("word_count", len(chunk.get("text", "").split())))
            })
            valid_embeddings.append(emb)

        if ids:
            try:
                where_del = {"$and": [{"filename": filename}, {"user_id": user_id_str}]}
                existing = self.collection.get(where=where_del)
                if existing and existing.get("ids"):
                    self.collection.delete(ids=existing["ids"])
            except Exception:
                pass

            self.collection.add(
                ids=ids,
                embeddings=valid_embeddings,
                documents=documents,
                metadatas=metadatas
            )
            print(f"[CHROMADB] Indexed {len(ids)} chunks (user: {user_id_str}, doc: {filename}). Total vectors: {self.collection.count()}")

    def query(
        self,
        query_vector: List[float],
        top_k: int = 4,
        filename_filter: Optional[str] = None,
        user_id: Optional[int] = None
    ) -> List[Tuple[float, Document]]:
        """Queries ChromaDB with user_id and document_id isolation filters."""
        if not self.is_available or self.collection.count() == 0:
            return []

        conditions = []
        if user_id is not None:
            conditions.append({"user_id": {"$in": [str(user_id), "shared"]}})
        if filename_filter and filename_filter != "all":
            conditions.append({"filename": filename_filter})

        where_clause = None
        if len(conditions) > 1:
            where_clause = {"$and": conditions}
        elif len(conditions) == 1:
            where_clause = conditions[0]

        try:
            results = self.collection.query(
                query_embeddings=[query_vector],
                n_results=top_k,
                where=where_clause,
                include=["documents", "metadatas", "distances"]
            )
        except Exception as e:
            print(f"[CHROMADB QUERY ERROR] {e}")
            return []

        scored_docs = []
        if results and results.get("documents") and len(results["documents"]) > 0:
            docs = results["documents"][0]
            metas = results["metadatas"][0] if results.get("metadatas") else [{}] * len(docs)
            distances = results["distances"][0] if results.get("distances") else [1.0] * len(docs)

            for doc_text, meta, dist in zip(docs, metas, distances):
                cosine_sim = max(0.0, min(1.0, 1.0 - float(dist)))
                langchain_doc = Document(
                    page_content=doc_text,
                    metadata=meta
                )
                scored_docs.append((cosine_sim, langchain_doc))

        return scored_docs

    def delete_document(self, filename: str, user_id: Optional[int] = None):
        """Removes vectors belonging to this document and user from ChromaDB."""
        if not self.is_available:
            return
        try:
            user_id_str = str(user_id) if user_id is not None else None
            if user_id_str:
                where_del = {"$and": [{"filename": filename}, {"user_id": user_id_str}]}
            else:
                where_del = {"filename": filename}

            existing = self.collection.get(where=where_del)
            if existing and existing.get("ids"):
                self.collection.delete(ids=existing["ids"])
                print(f"[CHROMADB] Deleted {len(existing['ids'])} vectors for '{filename}' from ChromaDB.")
        except Exception as e:
            print(f"[CHROMADB DELETE ERROR] {e}")


class LangChainRAGStore:
    """
    RAG Store Architecture:
    - MongoDB is the DURABLE SOURCE OF TRUTH (survives Render spin-down & container resets).
    - ChromaDB is the FAST SEARCHABLE INDEX.
    - If ChromaDB data is lost (Render free-tier ephemeral disk), index is automatically rebuilt from MongoDB.
    - If ChromaDB is down, retrieval falls back to vector cosine similarity in MongoDB.
    - Resolves deictic shortcuts ('here', 'in here', 'this', 'above') so short intuitive prompts work effortlessly!
    """
    def __init__(self):
        self.documents_meta: Dict[str, Dict[str, Any]] = {}
        self.processor = DocumentProcessor()
        api_key = (
            os.getenv("GEMINI_API_KEY", "").strip() or
            os.getenv("GOOGLE_API_KEY", "").strip() or
            os.getenv("OPENAI_API_KEY", "").strip()
        )
        self.embedding_manager = EmbeddingManager(api_key)
        self.chroma_db = ChromaVectorDB()
        self.load_from_db()

    def load_from_db(self):
        """Loads document metadata from database and self-heals ChromaDB if it lost index data."""
        try:
            db_docs = get_all_documents_db()
            for doc_item in db_docs:
                filename = doc_item["title"]
                subject = doc_item["subject"]
                total_pages = doc_item["totalPages"]
                chunks_count = doc_item.get("chunks_count", 0)

                self.documents_meta[filename] = {
                    "doc_id": filename,
                    "title": filename,
                    "subject": subject,
                    "totalPages": total_pages,
                    "chunks_count": chunks_count
                }
            print(f"[VECTOR STORE] Loaded metadata for {len(self.documents_meta)} document(s).")

            if self.chroma_db.is_available:
                chroma_count = self.chroma_db.collection.count()
                if chroma_count == 0 and len(self.documents_meta) > 0:
                    print("[RENDER SELF-HEAL] ChromaDB has 0 vectors. Rebuilding index from durable MongoDB source of truth...")
                    self.rebuild_index_from_db()

        except Exception as e:
            print("[VECTOR STORE] Error initializing vector store metadata:", e)

    def rebuild_index_from_db(self, filename: Optional[str] = None, user_id: Optional[Any] = None) -> int:
        """
        Rebuilds ChromaDB vector index directly from MongoDB source of truth.
        Solves Render free-tier spin-down filesystem resets.
        """
        chunks = get_all_chunks_with_embeddings_db(filename=filename, user_id=user_id)
        if not chunks and filename:
            raw_chunks = get_document_chunks_from_db(filename, user_id=user_id)
            if raw_chunks:
                texts = [c["text"] for c in raw_chunks]
                embeddings = self.embedding_manager.embed_documents(texts)
                for c, emb in zip(raw_chunks, embeddings):
                    c["embedding"] = emb
                save_document_chunks_db(filename, raw_chunks, user_id=user_id)
                chunks = get_all_chunks_with_embeddings_db(filename=filename, user_id=user_id)

        if not chunks:
            return 0

        grouped: Dict[Tuple[Any, str], List[Dict[str, Any]]] = {}
        for c in chunks:
            key = (c.get("user_id"), c["filename"])
            grouped.setdefault(key, []).append(c)

        total_indexed = 0
        for (u_id, fn), ch_list in grouped.items():
            embeddings = [c["embedding"] for c in ch_list]
            self.chroma_db.add_chunks(fn, ch_list, embeddings, user_id=u_id)
            total_indexed += len(ch_list)

        print(f"[VECTOR STORE] Re-indexed {total_indexed} chunks into ChromaDB from MongoDB.")
        return total_indexed

    def add_documents(self, filename: str, subject: str, total_pages: int, docs: List[Document], user_id: Optional[Any] = None):
        """
        Transactional Upload:
        1. Save chunks and embeddings into MongoDB FIRST (Durable Source of Truth).
        2. Attempt insertion into ChromaDB index.
        3. If ChromaDB fails, document is still safely persisted in MongoDB, and fallback works!
        """
        self.documents_meta[filename] = {
            "doc_id": filename,
            "title": filename,
            "subject": subject,
            "totalPages": total_pages,
            "chunks_count": len(docs)
        }

        chunk_texts = [d.page_content for d in docs]
        embeddings = self.embedding_manager.embed_documents(chunk_texts)

        chunks_data = []
        for idx, (doc, emb) in enumerate(zip(docs, embeddings)):
            chunks_data.append({
                "page": doc.metadata.get("page", 1),
                "text": doc.page_content,
                "word_count": doc.metadata.get("word_count", len(doc.page_content.split())),
                "embedding": emb
            })

        save_document_chunks_db(filename, chunks_data, user_id=user_id)
        print(f"[PERSISTENCE] Saved {len(chunks_data)} chunks in MongoDB source of truth for '{filename}'.")

        try:
            self.chroma_db.add_chunks(filename, chunks_data, embeddings, user_id=user_id)
        except Exception as chroma_err:
            print(f"[CHROMADB RESILIENCE WARNING] Insertion into ChromaDB failed ({chroma_err}). MongoDB source of truth is intact and will handle retrieval.")

    def delete_document(self, filename: str, user_id: Optional[Any] = None):
        """Deletes document from both ChromaDB and MongoDB."""
        if filename in self.documents_meta:
            del self.documents_meta[filename]

        self.chroma_db.delete_document(filename, user_id=user_id)
        delete_document_db(filename, user_id=user_id)
        print(f"[VECTOR STORE] Deleted document '{filename}' from ChromaDB and MongoDB.")

    def _resolve_document_shortcuts(self, query: str, filename: Optional[str]) -> Tuple[str, str]:
        """
        Resolves indirect references and shortcuts:
        - Deictic markers: 'here', 'in here', 'from here', 'this', 'above'
        - Document pronouns: 'in it', 'from it', 'what does it say', 'its main points'
        to refer explicitly to the active document.
        Returns: (resolved_query, clean_semantic_query)
        Example:
        'what are the tools used here' -> resolved: 'what are the tools used in this document', clean: 'tools used'
        'what does it say about Docker' -> resolved: 'what does the document say about Docker', clean: 'Docker'
        """
        if not filename or filename == "all":
            return query, query

        # 1. Substitute verbs + indirect targets ('mentioned in it', 'used here', etc.)
        resolved = re.sub(
            r'\b(used|mentioned|given|listed|described|explained|discussed|written|stated|shown|found|covered)\s+(?:in\s+)?(?:here|in here|above|this|it)\b',
            r'\1 in the document',
            query,
            flags=re.IGNORECASE
        )
        resolved = re.sub(r'\b(?:in|from|inside|within)\s+(?:here|it)\b', 'in the document', resolved, flags=re.IGNORECASE)
        resolved = re.sub(r'\bhere\b', 'in this document', resolved, flags=re.IGNORECASE)
        resolved = re.sub(r'\bwhat\s+does\s+it\s+(?:say|tell|mention|state|discuss)\s+(?:about\s+)?', 'what does the document say about ', resolved, flags=re.IGNORECASE)
        resolved = re.sub(r'\b(?:its|the\s+doc\'s)\s+(tools|points|topics|summary|overview|conclusions|takeaways|concepts|findings|features|sections|chapters|advantages|disadvantages)\b', r'the document \1', resolved, flags=re.IGNORECASE)
        resolved = re.sub(r'\bthis\s+(?:doc|document|pdf|file|paper|notes)\b', 'this document', resolved, flags=re.IGNORECASE)
        resolved = re.sub(r'\b(?:the|this)\s+above\b', 'this document', resolved, flags=re.IGNORECASE)

        # 2. Extract clean semantic query (strip generic question prefixes, conversational fillers, and document references)
        clean_semantic = re.sub(
            r'^(?:what\s+(?:is|are|was|were|does)\s+(?:the\s+|it\s+)?(?:document\s+say\s+about\s+)?|can\s+you\s+(?:tell\s+me|mention|list|explain)\s+|mention\s+(?:the\s+)?|list\s+(?:the\s+)?|tell\s+me\s+about\s+|explain\s+(?:the\s+)?)',
            '',
            resolved,
            flags=re.IGNORECASE
        )
        clean_semantic = re.sub(
            r'\b(?:in\s+(?:this\s+)?document|in\s+the\s+document|from\s+this\s+document|in\s+it|from\s+it|about\s+it)\b',
            '',
            clean_semantic,
            flags=re.IGNORECASE
        ).strip()
        if not clean_semantic:
            clean_semantic = resolved

        if resolved != query:
            print(f"[SHORTCUT RESOLVED] '{query}' -> resolved: '{resolved}', clean_semantic: '{clean_semantic}'")

        return resolved, clean_semantic

    def search_relevant_documents_with_scores(
        self,
        query: str,
        top_k: int = 4,
        subject_filter: Optional[str] = None,
        filename_filter: Optional[str] = None,
        min_threshold: float = 0.30,
        user_id: Optional[int] = None,
        clean_semantic_query: Optional[str] = None
    ) -> List[Tuple[float, Document]]:
        """
        Searches ChromaDB vector database with document & user isolation.
        Performs multi-representation vector search for shortcuts (e.g. 'what are the tools used here' & 'tools used').
        Uses stopword-filtered lexical scoring to prevent question prefixes from penalizing relevance.
        """
        clean_query = query.lower().strip()
        all_tokens = set(re.findall(r'\b\w+\b', clean_query))
        meaningful_tokens = [tok for tok in all_tokens if tok not in STOPWORDS and len(tok) > 1]
        if not meaningful_tokens:
            meaningful_tokens = list(all_tokens)

        # Generate embeddings for primary query and focused semantic keywords
        query_vectors = [self.embedding_manager.embed_query(query)]
        if clean_semantic_query and clean_semantic_query.lower().strip() != clean_query:
            query_vectors.append(self.embedding_manager.embed_query(clean_semantic_query))

        chroma_candidates: Dict[str, Tuple[float, Document]] = {}

        if self.chroma_db.is_available:
            try:
                for q_vec in query_vectors:
                    res_list = self.chroma_db.query(
                        query_vector=q_vec,
                        top_k=top_k,
                        filename_filter=filename_filter,
                        user_id=user_id
                    )
                    for sim, doc in res_list:
                        doc_key = doc.page_content[:100]
                        if doc_key not in chroma_candidates or sim > chroma_candidates[doc_key][0]:
                            chroma_candidates[doc_key] = (sim, doc)
            except Exception as e:
                print(f"[CHROMADB SEARCH ERROR] {e}. Falling back to MongoDB.")

        # If ChromaDB returned 0 results, check if MongoDB has chunks (e.g. Render spin-down recovery)
        if not chroma_candidates and filename_filter and filename_filter != "all":
            db_chunks = get_all_chunks_with_embeddings_db(filename=filename_filter, user_id=user_id)
            if db_chunks:
                print(f"[SELF-HEALING] Rebuilding missing ChromaDB index for '{filename_filter}' from MongoDB...")
                try:
                    self.rebuild_index_from_db(filename=filename_filter, user_id=user_id)
                    for q_vec in query_vectors:
                        res_list = self.chroma_db.query(
                            query_vector=q_vec,
                            top_k=top_k,
                            filename_filter=filename_filter,
                            user_id=user_id
                        )
                        for sim, doc in res_list:
                            doc_key = doc.page_content[:100]
                            if doc_key not in chroma_candidates or sim > chroma_candidates[doc_key][0]:
                                chroma_candidates[doc_key] = (sim, doc)
                except Exception as rebuild_err:
                    print(f"[SELF-HEALING NOTICE] Could not re-index into ChromaDB: {rebuild_err}")

        if chroma_candidates:
            scored = []
            for vec_sim, doc in chroma_candidates.values():
                chunk_lower = doc.page_content.lower()
                token_matches = sum(1 for tok in meaningful_tokens if tok in chunk_lower)
                lexical_ratio = (token_matches / len(meaningful_tokens)) if meaningful_tokens else 0.0

                # Check phrase match using either clean query or focused semantic query
                phrase_boost = 0.25 if (clean_query in chunk_lower or (clean_semantic_query and clean_semantic_query.lower() in chunk_lower)) else 0.0

                combined_score = min(1.0, (vec_sim * 0.70) + (lexical_ratio * 0.20) + (phrase_boost * 0.10))
                if combined_score >= min_threshold or phrase_boost > 0:
                    scored.append((combined_score, doc))

            scored.sort(key=lambda x: x[0], reverse=True)
            return scored[:top_k]

        # FALLBACK: Search vector embeddings stored in MongoDB (Durable Source of Truth)
        print("[VECTOR FALLBACK] Querying vector embeddings directly from MongoDB source of truth...")
        chunk_records = get_all_chunks_with_embeddings_db(filename=filename_filter, user_id=user_id)
        if not chunk_records and filename_filter and filename_filter != "all":
            raw_chunks = get_document_chunks_from_db(filename_filter, user_id=user_id)
            if raw_chunks:
                texts = [c["text"] for c in raw_chunks]
                computed_embeddings = self.embedding_manager.embed_documents(texts)
                for rc, emb in zip(raw_chunks, computed_embeddings):
                    rc["embedding"] = emb
                save_document_chunks_db(filename_filter, raw_chunks, user_id=user_id)
                chunk_records = get_all_chunks_with_embeddings_db(filename=filename_filter, user_id=user_id)

        if not chunk_records:
            return []

        primary_vec = query_vectors[0]
        fallback_scored = []
        for item in chunk_records:
            doc_emb = item.get("embedding")
            if not doc_emb:
                continue

            # Compare against both query vector and semantic vector, pick highest
            vec_sim = cosine_similarity(primary_vec, doc_emb)
            if len(query_vectors) > 1:
                alt_sim = cosine_similarity(query_vectors[1], doc_emb)
                vec_sim = max(vec_sim, alt_sim)

            chunk_text = item.get("text", "")
            chunk_lower = chunk_text.lower()
            token_matches = sum(1 for tok in meaningful_tokens if tok in chunk_lower)
            lexical_ratio = (token_matches / len(meaningful_tokens)) if meaningful_tokens else 0.0
            phrase_boost = 0.25 if (clean_query in chunk_lower or (clean_semantic_query and clean_semantic_query.lower() in chunk_lower)) else 0.0

            combined_score = min(1.0, (vec_sim * 0.70) + (lexical_ratio * 0.20) + (phrase_boost * 0.10))
            if combined_score >= min_threshold or phrase_boost > 0:
                doc = Document(
                    page_content=chunk_text,
                    metadata={
                        "filename": item.get("filename"),
                        "title": item.get("filename"),
                        "user_id": item.get("user_id"),
                        "page": item.get("page", 1),
                        "chunk_index": item.get("chunk_index", 0),
                        "word_count": item.get("word_count", len(chunk_text.split()))
                    }
                )
                fallback_scored.append((combined_score, doc))

        fallback_scored.sort(key=lambda x: x[0], reverse=True)
        return fallback_scored[:top_k]

    def _identify_request_type(self, query: str, active_filename: Optional[str]) -> Tuple[str, Dict[str, Any]]:
        """
        Identifies whether the user request is a 'summary' or a 'question'.
        Handles shortcuts like 'summarize here', 'summarize this', 'overview of this'.
        """
        clean = query.lower().strip()

        summary_patterns = [
            r'\bsummar(y|iz(e|ation|ing)|is(e|ation|ing))\b',
            r'\boverview\b',
            r'\bwhat\s+is\s+(this|the|here|it)(\s+(doc|document|pdf|file))?\s+about\b',
            r'\bwhat\s+is\s+(in\s+here|written\s+here|covered\s+here|given\s+here)\b',
            r'\bbrief\s+of\s+(this|the|here|it)\b',
            r'\bmain\s+points\s+(of|from)\s+(this|the|here|it)\b',
            r'\bkey\s+takeaways\s+(of|from)\s+(this|the|here|it)\b'
        ]

        is_summary = any(re.search(pat, clean) for pat in summary_patterns)
        if is_summary:
            chapter_match = re.search(r'(?:chapter|unit|section)\s+(\d+|[ivxlcdm]+|[a-z]+)', clean)
            if chapter_match:
                return ("summary", {"type": "chapter", "chapter": chapter_match.group(1)})
            return ("summary", {"type": "document"})

        return ("question", {})

    def _generate_document_summary(
        self,
        filename: str,
        meta_info: Dict[str, Any],
        llm: ChatGoogleGenerativeAI,
        chapter_info: Optional[str] = None,
        user_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        SEPARATE SUMMARY WORKFLOW:
        Does NOT rely on ChromaDB's top-k similarity search.
        Retrieves ALL chunks of the active document in page order from MongoDB.
        """
        chunks = get_document_chunks_from_db(filename, user_id=user_id)
        if not chunks:
            return {
                "answerText": f"⚠️ Document **`{filename}`** does not have any saved pages to summarize.",
                "sources": [],
                "consentRequired": False
            }

        # Filter by chapter if requested
        if chapter_info:
            filtered = [
                c for c in chunks
                if re.search(rf'\b(?:chapter|unit|section)\s*{re.escape(chapter_info)}\b', c["text"], re.IGNORECASE)
            ]
            if filtered:
                chunks = filtered

        total_pages = max([c.get("page", 1) for c in chunks]) if chunks else 1

        if len(chunks) <= 8:
            combined_content = "\n\n".join([f"[Page {c.get('page', 1)}]: {c['text']}" for c in chunks])
            summary_prompt = ChatPromptTemplate.from_messages([
                ("system", (
                    f"You are an expert academic study assistant. Provide a structured, comprehensive, and engaging summary of **{filename}**.\n\n"
                    "Structure your output cleanly using markdown:\n"
                    "## 📌 Executive Overview\n"
                    "A concise high-level synopsis.\n\n"
                    "## 🔑 Core Concepts & Key Topics\n"
                    "Bullet points with explanations of the primary subjects discussed.\n\n"
                    "## 💡 Important Takeaways & Definitions\n"
                    "Key takeaways, formulas, or conclusions.\n\n"
                    "Reference relevant page numbers in your summary."
                )),
                ("human", f"Please summarize the following document content in page order:\n\n{combined_content}")
            ])
            chain = summary_prompt | llm
            try:
                res = chain.invoke({})
                summary_text = _extract_llm_text(res)
            except Exception as e:
                summary_text = f"❌ Error generating summary: {str(e)}"
        else:
            # Multi-section synthesis for longer documents
            batch_size = 6
            section_summaries = []
            for i in range(0, len(chunks), batch_size):
                batch = chunks[i:i + batch_size]
                batch_text = "\n\n".join([f"[Page {c.get('page', 1)}]: {c['text']}" for c in batch])
                page_start = batch[0].get("page", 1)
                page_end = batch[-1].get("page", page_start)

                sec_prompt = ChatPromptTemplate.from_messages([
                    ("system", "Summarize this section of the study document concisely highlighting main concepts."),
                    ("human", f"Section Pages {page_start} - {page_end}:\n\n{batch_text}")
                ])
                try:
                    res_sec = (sec_prompt | llm).invoke({})
                    sec_text = _extract_llm_text(res_sec)
                    section_summaries.append(f"### Section: Pages {page_start}–{page_end}\n{sec_text}")
                except Exception:
                    continue

            combined_sections = "\n\n".join(section_summaries)
            final_prompt = ChatPromptTemplate.from_messages([
                ("system", (
                    f"You are an expert academic study assistant. You are given section-by-section summaries of the document **{filename}**.\n"
                    "Synthesize them into an authoritative, beautifully structured final summary:\n\n"
                    "## 📌 Executive Overview\n"
                    "## 🔑 Core Concepts & Key Topics\n"
                    "## 💡 Important Takeaways & Findings\n\n"
                    "Maintain logical flow and clarity for study review."
                )),
                ("human", f"Sectional Summaries:\n\n{combined_sections}")
            ])
            try:
                final_res = (final_prompt | llm).invoke({})
                summary_text = _extract_llm_text(final_res)
            except Exception as e:
                summary_text = f"❌ Error synthesizing document summary: {str(e)}"

        sources = [{
            "docId": filename,
            "title": filename,
            "page": f"1–{total_pages}",
            "subject": "Full Document",
            "confidenceScore": 1.0,
            "relevanceScore": 1.0,
            "relevanceLabel": "Document Summary",
            "snippet": f"Complete multi-page synthesis of '{filename}' in page order.",
            "fullText": "Full document processed in page order."
        }]

        return {
            "answerText": summary_text,
            "sources": sources,
            "consentRequired": False,
            "notFoundInDoc": False,
            "retrieved_docs_count": len(chunks)
        }

    def _is_greeting(self, query: str) -> bool:
        clean = re.sub(r'[^\w\s]', '', query.lower()).strip()
        words = clean.split()
        if not words:
            return True

        greetings = {
            'hi', 'hello', 'hey', 'greetings', 'good morning', 'good afternoon', 'good evening',
            'howdy', 'hola', 'sup', 'yo', 'thanks', 'thank you', 'thx', 'bye', 'goodbye',
            'who are you', 'what is your name', 'how are you', 'what can you do', 'help', 'test',
            'nice to meet you', 'ok', 'okay', 'great', 'awesome', 'thank u', 'thnk u'
        }

        if clean in greetings or (len(words) <= 3 and any(w in greetings for w in words)):
            return True

        return False

    def _get_document_metadata(self, filename: str, user_id: Optional[Any] = None) -> Dict[str, Any]:
        """Fetch metadata for the active document from cache or MongoDB."""
        meta = self.documents_meta.get(filename)
        if not meta:
            try:
                all_docs = get_all_documents_db(user_id=user_id)
                for doc in all_docs:
                    doc_name = doc.get("title") or doc.get("doc_id")
                    if doc_name:
                        self.documents_meta[doc_name] = {
                            "doc_id": doc_name,
                            "title": doc_name,
                            "subject": doc.get("subject", "General"),
                            "totalPages": doc.get("totalPages", 1),
                            "chunks_count": doc.get("chunks_count", 0),
                        }
                meta = self.documents_meta.get(filename)
            except Exception as e:
                print(f"[METADATA LOOKUP NOTICE] Could not load metadata for '{filename}': {e}")

        if meta:
            return meta
        return {
            "doc_id": filename,
            "title": filename,
            "subject": "General",
            "totalPages": "Unknown",
            "chunks_count": "Unknown",
        }

    def _is_common_doc_question(self, query: str) -> bool:
        """
        Detects common meta/conversational/capability questions about the active document
        that should be answered directly without running vector search on document chunks.
        """
        clean = re.sub(r'[^\w\s]', ' ', query.lower())
        clean = re.sub(r'\s+', ' ', clean).strip()
        if not clean:
            return False

        # Never bypass doc search/summary if user asks for summary, specific content, or chapter/page number
        if re.search(r'\bsummar(y|iz(e|ing|ation)|is(e|ing|ation))\b|\boverview\b|\btakeaways\b|\bmain points\b|\bbrief\b', clean):
            return False
        if re.search(r'\b(page|chapter|unit|section|topic)\s+\d+\b', clean):
            return False
        if re.search(r'\bsay about\b|\bmentioned about\b|\baccording to\b', clean):
            return False

        common_doc_patterns = [
            # Document name / title / identity
            r'\b(what|which)\s+(is\s+)?(the\s+)?(name|title)\s+of\s+(this|the)\s+(doc|document|file|pdf)\b',
            r'\bwhat\s+(doc|document|file|pdf)\s+(is\s+this|am\s+i\s+(reading|viewing|opening|on|in)|is\s+open)\b',
            r'\bwhich\s+(doc|document|file|pdf)\s+(is\s+this|is\s+open)\b',
            r'^(this\s+)?(doc|document|file|pdf)\s+(name|title)$',
            # Page count / chunks / subject / file metadata
            r'\bhow\s+many\s+(pages|chunks)\b',
            r'\b(number\s+of|total|count\s+of)\s+(pages|chunks)\b',
            r'\b(page|chunk)\s+count\b',
            r'\bhow\s+long\s+is\s+(this|the)\s+(doc|document|file|pdf)\b',
            r'\bwhat\s+(is\s+the\s+)?subject\s+(of\s+)?(this|the)\s+(doc|document|file|pdf)\b',
            r'\b(doc|document|file|pdf)\s+(info|information|details|metadata|stats)\b',
            # Document readiness / assistant capabilities / study guidance
            r'\b(is|has)\s+(this|the)\s+(doc|document|file|pdf)\s+(loaded|uploaded|indexed|ready)\b',
            r'\b(can|do)\s+you\s+(read|see|access|have)\s+(this|the)\s+(doc|document|file|pdf)\b',
            r'\bwhat\s+(?:(?:kind\s+of\s+|type\s+of\s+)?questions\s+)?(?:can|could|should)\s+(?:you|i)\s+(?:do|ask)\s+(?:with|about|for|from)\s+(?:this|the|here)\b',
            r'\bhow\s+(?:can|could|do|should)\s+(?:you|i)\s+(?:help|use|study)\s+(?:me\s+)?(?:with\s+)?(?:this|the)?\s*(?:doc|document|file|pdf)?\b',
            r'\b(suggest|give\s+me|what\s+are)\s+(some\s+)?(sample\s+)?(questions|study\s+tips)\b',
            r'\b(can\s+you|how\s+(do|to))\s+(generate|create|make)\s+(a\s+)?(quiz|test|mcqs?)\b',
        ]
        return any(re.search(pat, clean) for pat in common_doc_patterns)

    def _answer_common_doc_question(
        self,
        query: str,
        filename: str,
        llm: ChatGoogleGenerativeAI,
        formatted_history_text: str,
        user_id: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Answers common questions about the active document directly using metadata without vector search."""
        meta = self._get_document_metadata(filename, user_id=user_id)
        doc_title = meta.get("title") or filename
        subject = meta.get("subject") or "General"
        total_pages = meta.get("totalPages", "Unknown")
        chunks_count = meta.get("chunks_count", "Unknown")

        system_instruction = (
            "You are a helpful AI Study Assistant. The student is asking a common/general question about their active document.\n"
            "Answer directly, clearly, and concisely using the document metadata and capabilities below—do NOT pretend to search document text.\n\n"
            f"=== ACTIVE DOCUMENT METADATA ===\n"
            f"- Document Name: {doc_title}\n"
            f"- Subject: {subject}\n"
            f"- Total Pages: {total_pages}\n"
            f"- Indexed Chunks: {chunks_count}\n\n"
            "=== WHAT YOU CAN DO WITH THIS DOCUMENT ===\n"
            "- Summarize the full document or a specific chapter/section.\n"
            "- Answer detailed content questions with exact page citations.\n"
            "- Generate interactive multiple-choice quizzes (via the Quiz tab).\n"
            "- Explain difficult concepts or give study tips.\n"
        )
        prompt = ChatPromptTemplate.from_messages([
            ("system", system_instruction + ("\n" + formatted_history_text if formatted_history_text else "")),
            ("human", "{input}")
        ])
        try:
            res = (prompt | llm).invoke({"input": query})
            answer_text = _extract_llm_text(res)
        except Exception:
            answer_text = (
                f"You currently have **`{doc_title}`** open "
                f"(Subject: **{subject}**, Pages: **{total_pages}**, Indexed Chunks: **{chunks_count}**). "
                "You can ask me to summarize it, explain specific concepts from it, or generate a quiz!"
            )

        return {
            "answerText": answer_text,
            "sources": [],
            "consentRequired": False,
            "notFoundInDoc": False,
            "retrieved_docs_count": 0
        }

    def _contextualize_query(
        self,
        query: str,
        chat_history: List[Dict[str, Any]],
        llm: ChatGoogleGenerativeAI,
        filename_filter: Optional[str] = None
    ) -> Tuple[str, str]:
        """
        Contextualizes user queries by:
        1. Resolving shortcuts ('here', 'in here', 'this doc') to the active document.
        2. Rephrasing follow-up questions using recent chat history when pronouns are detected.
        Returns: (resolved_query, clean_semantic_query)
        """
        resolved_query, clean_semantic = self._resolve_document_shortcuts(query, filename_filter)

        if not chat_history:
            return resolved_query, clean_semantic

        formatted_history = []
        for msg in chat_history[-6:]:
            role = "User" if msg.get("sender") == "user" else "Assistant"
            text = str(msg.get("text", "")).strip()
            if text and not text.startswith("❌") and not text.startswith("⚠️"):
                if role == "Assistant" and len(text) > 250:
                    text = text[:250] + "..."
                formatted_history.append(f"{role}: {text}")

        if not formatted_history:
            return resolved_query, clean_semantic

        pronouns = [
            r'\bit\b', r'\bthis\b', r'\bthat\b', r'\bthey\b', r'\bthem\b', r'\bthese\b',
            r'\bthose\b', r'\bits\b', r'\bwhy\b', r'\bhow\b', r'\bwhat about\b', r'\bmore\b',
            r'\bexplain\b', r'\badvantage\b', r'\bdisadvantage\b', r'\bbenefit\b',
            r'\bhere\b', r'\bin here\b', r'\babove\b', r'\bfrom here\b'
        ]
        needs_context = any(re.search(p, query.lower()) for p in pronouns) or len(query.split()) <= 4

        if not needs_context:
            return resolved_query, clean_semantic

        history_str = "\n".join(formatted_history)
        doc_note = f"The student is actively reading the study document '{filename_filter}'. Shortcuts like 'here', 'this', 'it' refer to this document." if filename_filter else ""
        prompt_text = (
            "Given the following conversation history and a student's follow-up question, rephrase the follow-up question into a clear standalone search query that can be understood without the conversation history. "
            f"{doc_note}\n"
            "Do NOT answer the question. Only output the reformulated standalone search query.\n\n"
            f"Conversation History:\n{history_str}\n\n"
            f"Follow-Up Question: {query}\n\n"
            "Standalone Query:"
        )

        try:
            res = llm.invoke(prompt_text)
            rephrased = _extract_llm_text(res).strip()
            if rephrased and len(rephrased) > 2:
                rephrased = rephrased.strip('"\'')
                print(f"[Follow-Up] Query '{query}' rephrased to standalone: '{rephrased}'")
                _, clean_rephrased = self._resolve_document_shortcuts(rephrased, filename_filter)
                return rephrased, clean_rephrased
        except Exception as e:
            print("Query contextualization error:", e)

        return resolved_query, clean_semantic

    def run_langchain_rag_chain(
        self,
        query: str,
        subject_filter: Optional[str] = "all",
        filename_filter: Optional[str] = None,
        allow_general: bool = False,
        chat_history: Optional[List[Dict[str, Any]]] = None,
        user_id: Optional[int] = None
    ) -> Dict[str, Any]:
        api_key = (
            os.getenv("GEMINI_API_KEY", "").strip() or
            os.getenv("GOOGLE_API_KEY", "").strip() or
            os.getenv("OPENAI_API_KEY", "").strip()
        )
        model_name = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()

        if not api_key or api_key in ["your_gemini_api_key_here", "your_openai_api_key_here"]:
            return {
                "answerText": (
                    "⚠️ **Google Gemini API Key Missing**\n\n"
                    "Please set your Gemini API Key in `backend/.env.local` (or `backend/.env.cloud`):\n\n"
                    "```env\nGEMINI_API_KEY=AIzaSy...\n```\n\n"
                    "💡 **Get a Free Gemini API Key**: [Google AI Studio](https://aistudio.google.com/app/apikey)\n\n"
                    "Then restart the backend server!"
                ),
                "sources": [],
                "consentRequired": False,
                "notFoundInDoc": False
            }

        llm = ChatGoogleGenerativeAI(model=model_name, google_api_key=api_key, temperature=0.2)
        is_doc_specific = bool(filename_filter and filename_filter != "all")

        # Format recent conversation history for prompt inclusion
        formatted_history_text = ""
        if chat_history:
            history_lines = []
            for msg in (chat_history or [])[-6:]:
                role = "Human" if msg.get("sender") == "user" else "Assistant"
                text = str(msg.get("text", "")).strip()
                if text and not text.startswith("❌") and not text.startswith("⚠️"):
                    if role == "Assistant" and len(text) > 300:
                        text = text[:300] + "..."
                    history_lines.append(f"{role}: {text}")
            if history_lines:
                formatted_history_text = "=== RECENT CONVERSATION HISTORY ===\n" + "\n".join(history_lines) + "\n\n"

        # 0. Check Greeting
        if self._is_greeting(query):
            doc_ctx = f" for active document **`{filename_filter}`**" if is_doc_specific else ""
            system_instruction = (
                f"You are a warm, polite, and helpful AI Study Assistant{doc_ctx}. "
                "Respond warmly, politely, and concisely to the user's greeting, and offer to help them with their questions or study material."
            )
            prompt = ChatPromptTemplate.from_messages([
                ("system", system_instruction + ("\n\n" + formatted_history_text if formatted_history_text else "")),
                ("human", "{input}")
            ])
            chain = prompt | llm
            try:
                res = chain.invoke({"input": query})
                answer_text = _extract_llm_text(res)
            except Exception:
                answer_text = f"Hello! 👋 I'm your AI Study Assistant{doc_ctx}. How can I help you with your studies today?"

            return {
                "answerText": answer_text,
                "sources": [],
                "consentRequired": False,
                "notFoundInDoc": False,
                "retrieved_docs_count": 0
            }

        # 0.5 Common questions about the active document (metadata / capabilities / study help) -> answer directly without searching chunks
        if is_doc_specific and self._is_common_doc_question(query):
            return self._answer_common_doc_question(
                query=query,
                filename=filename_filter,
                llm=llm,
                formatted_history_text=formatted_history_text,
                user_id=user_id
            )

        # 1. Flow A: Separate Document Summary Request Flow
        req_type, req_details = self._identify_request_type(query, filename_filter)
        if req_type == "summary" and is_doc_specific:
            return self._generate_document_summary(
                filename=filename_filter,
                meta_info=self.documents_meta.get(filename_filter, {}),
                llm=llm,
                chapter_info=req_details.get("chapter"),
                user_id=user_id
            )

        # 2. Contextualize query and resolve shortcuts ('here', 'in here', 'this doc')
        resolved_search_query, clean_semantic_query = self._contextualize_query(
            query=query,
            chat_history=chat_history or [],
            llm=llm,
            filename_filter=filename_filter
        )

        # 3. Flow B: Question Request Flow using ChromaDB Vector Index (with User Isolation)
        scored_docs = self.search_relevant_documents_with_scores(
            query=resolved_search_query,
            top_k=4,
            subject_filter=subject_filter,
            filename_filter=filename_filter,
            min_threshold=0.30,
            user_id=user_id,
            clean_semantic_query=clean_semantic_query
        )

        has_evidence = len(scored_docs) > 0 and scored_docs[0][0] >= 0.30

        if has_evidence:
            relevant_docs = [doc for score, doc in scored_docs]

            system_instruction = (
                f"You are an AI Study Assistant helping a student with the study document **`{filename_filter}`**.\n\n"
                "CRITICAL INSTRUCTIONS ON STUDENT SHORTCUTS & REFERENCES:\n"
                "- The student is actively reading this document right now. When the student refers to 'here', 'in here', 'from here', 'this', 'it', 'above', 'this doc', or 'the document', "
                f"they are specifically referring to the provided study material from **`{filename_filter}`**.\n"
                "- For example, 'what are the tools used here' means 'what tools are mentioned or used in this study document'.\n"
                "- Answer the student's question accurately, clearly, and concisely based strictly on the provided study material context.\n"
                "- Maintain full continuity with recent conversation when answering follow-up questions.\n"
                "- Carefully verify whether the provided study material context contains the answer to the question.\n"
                "- Only output '[NOT_IN_DOC]' if the provided study material context genuinely contains NO information whatsoever about the requested topic."
            )

            prompt = ChatPromptTemplate.from_messages([
                ("system", system_instruction + "\n\n" + formatted_history_text + "=== RETRIEVED STUDY MATERIAL CONTEXT (CHROMADB VECTORS) ===\n{context}"),
                ("human", "{input}")
            ])

            rag_chain = prompt | llm
            context_text = "\n\n".join(doc.page_content for doc in relevant_docs)

            try:
                # Pass resolved query so the model clearly interprets 'here' as 'in this document'
                res_answer = rag_chain.invoke({
                    "context": context_text,
                    "input": resolved_search_query
                })
                answer_text = _extract_llm_text(res_answer)
            except Exception as e:
                answer_text = f"❌ **LangChain Execution Error**: {str(e)}"

            if answer_text.startswith("[NOT_IN_DOC]"):
                if is_doc_specific and not allow_general:
                    return {
                        "answerText": f"I couldn't find enough information in {filename_filter} to answer your question. Would you like me to answer using general AI knowledge?",
                        "sources": [],
                        "consentRequired": True,
                        "notFoundInDoc": True,
                        "retrieved_docs_count": 0
                    }
                else:
                    clean_answer = answer_text.replace("[NOT_IN_DOC]", "").strip()
                    return {
                        "answerText": clean_answer,
                        "sources": [],
                        "consentRequired": False,
                        "notFoundInDoc": False,
                        "retrieved_docs_count": 0
                    }

            def get_rel_label(s: float) -> str:
                if s >= 0.65:
                    return "High Relevance"
                elif s >= 0.40:
                    return "Medium Relevance"
                else:
                    return "Low Relevance"

            sources = [
                {
                    "docId": d.metadata.get("filename"),
                    "title": d.metadata.get("filename"),
                    "page": d.metadata.get("page", 1),
                    "subject": d.metadata.get("subject", "General"),
                    "confidenceScore": round(score, 2),
                    "relevanceScore": round(score, 2),
                    "relevanceLabel": get_rel_label(score),
                    "snippet": d.page_content[:160] + "...",
                    "fullText": d.page_content
                }
                for score, d in scored_docs
            ]

            return {
                "answerText": answer_text,
                "sources": sources,
                "consentRequired": False,
                "notFoundInDoc": False,
                "retrieved_docs_count": len(sources)
            }
        else:
            if is_doc_specific and not allow_general:
                return {
                    "answerText": f"I couldn't find enough information in {filename_filter} to answer your question. Would you like me to answer using general AI knowledge?",
                    "sources": [],
                    "consentRequired": True,
                    "notFoundInDoc": True,
                    "retrieved_docs_count": 0
                }

            system_instruction = (
                "You are an AI Study Assistant. Answer the student's question accurately, clearly, and comprehensively using recent conversation history and your general knowledge. "
                "Maintain full continuity with previous questions and answers when answering follow-up questions. "
                "Use LaTeX math formatting ($...$ or $$...$$) where relevant."
            )
            prompt = ChatPromptTemplate.from_messages([
                ("system", system_instruction + ("\n\n" + formatted_history_text if formatted_history_text else "")),
                ("human", "{input}")
            ])

            chain = prompt | llm
            try:
                res = chain.invoke({"input": query})
                answer_text = _extract_llm_text(res)
            except Exception as e:
                answer_text = f"❌ **LLM Execution Error**: {str(e)}"

            return {
                "answerText": answer_text,
                "sources": [],
                "consentRequired": False,
                "notFoundInDoc": False,
                "retrieved_docs_count": 0
            }

    def get_documents(self) -> List[Dict[str, Any]]:
        return list(self.documents_meta.values())

    def get_chunks_for_document(self, filename: str, user_id: Optional[Any] = None) -> List[Dict[str, Any]]:
        """Retrieves chunks directly from MongoDB database with user isolation."""
        return get_document_chunks_from_db(filename, user_id=user_id)

    def generate_quiz(self, filename: str, num_questions: int = 10, difficulty: str = "Medium", user_id: Optional[Any] = None) -> Dict[str, Any]:
        """Generates quiz using chunks fetched directly from MongoDB database."""
        api_key = (
            os.getenv("GEMINI_API_KEY", "").strip() or
            os.getenv("GOOGLE_API_KEY", "").strip() or
            os.getenv("OPENAI_API_KEY", "").strip()
        )
        model_name = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()

        if not api_key:
            return {"status": "error", "message": "Gemini API key is missing in backend env configuration (.env.local / .env.cloud)."}

        db_chunks = get_document_chunks_from_db(filename, user_id=user_id)
        matching_chunks = [c["text"] for c in db_chunks]

        if not matching_chunks:
            return {"status": "error", "message": f"No content found in database for document '{filename}'"}

        combined_text = "\n\n".join(matching_chunks)
        words = combined_text.split()
        if len(words) > 10000:
            combined_text = " ".join(words[:10000]) + "\n...[truncated for quiz generation]"

        system_prompt = (
            f"You are an expert AI quiz author and educator. Generate a high-quality, comprehensive multiple-choice quiz (MCQ) "
            f"based STRICTLY on the provided study document content.\n\n"
            f"Requirements:\n"
            f"- Number of Questions: EXACTLY {num_questions}\n"
            f"- Difficulty Level: {difficulty}\n"
            f"- Output MUST be valid JSON only. Do not include markdown codeblocks or raw text outside the JSON object.\n"
            f"- Structure:\n"
            "{\n"
            f'  "title": "Quiz on {filename}",\n'
            '  "questions": [\n'
            '    {\n'
            '      "id": 1,\n'
            '      "question": "Question text here...",\n'
            '      "options": ["Option A", "Option B", "Option C", "Option D"],\n'
            '      "correct_answer": "Option A",\n'
            '      "explanation": "Detailed explanation based on the document text."\n'
            '    }\n'
            '  ]\n'
            "}\n\n"
            f"Make sure every question has 4 distinct options, and correct_answer EXACTLY matches one of the 4 strings in options."
        )

        llm = ChatGoogleGenerativeAI(model=model_name, google_api_key=api_key, temperature=0.3)
        messages = [
            SystemMessage(content=system_prompt),
            HumanMessage(content=f"STUDY DOCUMENT CONTENT:\n\n{combined_text}")
        ]

        try:
            res = llm.invoke(messages)
            raw_response = _extract_llm_text(res)

            clean_json = raw_response.strip()
            if "```" in clean_json:
                match = re.search(r'```(?:json)?\s*([\s\S]*?)\s*```', clean_json)
                if match:
                    clean_json = match.group(1).strip()
                else:
                    clean_json = re.sub(r'^```(?:json)?\s*', '', clean_json, flags=re.MULTILINE)
                    clean_json = re.sub(r'\s*```$', '', clean_json, flags=re.MULTILINE)

            quiz_data = json.loads(clean_json)
            raw_qs = quiz_data.get("questions", [])

            sanitized_questions = []
            for idx, q in enumerate(raw_qs):
                opts = q.get("options", [])
                if not isinstance(opts, list) or len(opts) < 2:
                    continue
                correct = q.get("correct_answer")
                if correct not in opts:
                    correct = opts[0]
                sanitized_questions.append({
                    "id": q.get("id", idx + 1),
                    "question": q.get("question", f"Question {idx + 1}"),
                    "options": opts,
                    "correct_answer": correct,
                    "explanation": q.get("explanation", "Based on the study document.")
                })

            if not sanitized_questions:
                return {"status": "error", "message": "Failed to parse questions from AI output."}

            return {
                "status": "success",
                "filename": filename,
                "num_questions": len(sanitized_questions),
                "title": quiz_data.get("title", f"Quiz on {filename}"),
                "questions": sanitized_questions
            }
        except Exception as e:
            print("Quiz generation parsing error:", e)
            return {"status": "error", "message": f"Quiz generation failed: {str(e)}"}
