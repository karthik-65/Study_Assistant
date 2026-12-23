#!/usr/bin/env python3
"""
Lightweight RAG Evaluation & Regression Suite for AI Study Assistant Backend.

Usage:
  python eval_rag.py          # Run offline routing, history, and chunking checks
  python eval_rag.py --live   # Also verify live MongoDB + RAG initialization
"""

import ast
import os
import re
import sys
from typing import Any, Dict, List, Optional, Tuple

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
RAG_PATH = os.path.join(BACKEND_DIR, "app", "rag_service.py")
PDF_PATH = os.path.join(BACKEND_DIR, "app", "pdf_processor.py")


def _load_rag_methods() -> Dict[str, Any]:
    """Load pure helper methods from rag_service.py without requiring MongoDB connection."""
    src = open(RAG_PATH, encoding="utf-8").read()
    mod = ast.parse(src)
    cls = next(n for n in mod.body if isinstance(n, ast.ClassDef) and n.name == "LangChainRAGStore")
    helper_fn = next(n for n in mod.body if isinstance(n, ast.FunctionDef) and n.name == "_extract_llm_text")

    wanted = {
        "_is_greeting",
        "_is_common_doc_question",
        "_identify_request_type",
        "_build_history_messages",
        "_build_merged_context",
    }
    methods = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name in wanted]

    class _Msg:
        def __init__(self, content: str):
            self.content = content

    class _Human(_Msg):
        pass

    class _AI(_Msg):
        pass

    class _Doc:
        def __init__(self, page_content: str, metadata: Dict[str, Any]):
            self.page_content = page_content
            self.metadata = metadata

    ns: Dict[str, Any] = {
        "re": re,
        "Any": Any,
        "Dict": Dict,
        "List": List,
        "Optional": Optional,
        "Tuple": Tuple,
        "HumanMessage": _Human,
        "AIMessage": _AI,
        "Document": _Doc,
    }
    exec(compile(ast.Module(body=[helper_fn, *methods], type_ignores=[]), RAG_PATH, "exec"), ns)
    ns["_Human"] = _Human
    ns["_AI"] = _AI
    ns["_Doc"] = _Doc
    return ns


def run_offline_eval():
    ns = _load_rag_methods()
    is_greeting = lambda q: ns["_is_greeting"](None, q)
    is_common = lambda q: ns["_is_common_doc_question"](None, q)
    req_type = lambda q: ns["_identify_request_type"](None, q, "notes.pdf")
    build_hist = lambda h: ns["_build_history_messages"](None, h)
    merge_ctx = lambda docs: ns["_build_merged_context"](None, docs)

    # 1. Greeting vs follow-up classification
    for g in ["hi", "hello there", "ok", "thanks", "ok thanks", "good morning"]:
        assert is_greeting(g), f"Expected greeting=True for: {g!r}"
    for non_g in ["ok explain more", "great, why does it happen?", "help me solve this", "make a test", "ok give example"]:
        assert not is_greeting(non_g), f"Expected greeting=False for follow-up: {non_g!r}"

    # 2. Common doc metadata/capability vs summary vs content routing
    for c in ["what is the name of this document?", "how many pages?", "what questions can i ask about this doc?", "how should i study this?"]:
        assert is_common(c), f"Expected common_doc=True for: {c!r}"
    for s in ["summary of the doc", "what is the summary of this pdf?", "summarize chapter 2", "what is this document about?"]:
        assert not is_common(s), f"Summary should not hit common_doc: {s!r}"
        assert req_type(s)[0] == "summary", f"Expected summary flow for: {s!r}"
    for q in ["what does this document say about Docker?", "explain page 4", "what are the tools used here?"]:
        assert not is_common(q), f"Content query should search doc: {q!r}"
        assert req_type(q)[0] == "question", f"Expected question flow for: {q!r}"

    # 3. History filtering & long-turn preservation
    sample_history = [
        {"sender": "assistant", "text": "📄 **Document indexed:** `notes.pdf`"},
        {"sender": "user", "text": "What is backpropagation?"},
        {"sender": "assistant", "text": "A" * 600 + " key detail at char 600"},
        {"sender": "assistant", "text": "I couldn't find enough information in notes.pdf to answer your question."},
        {"sender": "assistant", "text": "❌ Error something"},
        {"sender": "user", "text": "Explain that key detail"},
    ]
    turns = build_hist(sample_history)
    assert len(turns) == 3, f"Expected 3 clean turns, got {len(turns)}"
    assert isinstance(turns[0], ns["_Human"]) and isinstance(turns[1], ns["_AI"])
    assert "key detail at char 600" in turns[1].content, "Long assistant context was prematurely truncated!"

    # 4. Chunk merging order & deduplication
    Doc = ns["_Doc"]
    ctx_text, files = merge_ctx([
        (0.85, Doc("Second paragraph.", {"filename": "a.pdf", "page": 2, "chunk_index": 3})),
        (0.80, Doc("First paragraph.", {"filename": "a.pdf", "page": 1, "chunk_index": 0})),
        (0.75, Doc("Second paragraph.", {"filename": "a.pdf", "page": 2, "chunk_index": 3})),
    ])
    assert files == ["a.pdf"]
    assert ctx_text.index("Page 1") < ctx_text.index("Page 2")
    assert ctx_text.count("Second paragraph.") == 1

    # 5. PDF processor defaults
    pdf_src = open(PDF_PATH, encoding="utf-8").read()
    assert "chunk_size: int = 950" in pdf_src and "chunk_overlap: int = 150" in pdf_src

    print("[PASS] All offline RAG evaluation checks passed!")


def run_live_eval():
    sys.path.insert(0, BACKEND_DIR)
    from app.db import test_connection
    res = test_connection()
    assert res["status"] == "connected", f"Live DB check failed: {res}"
    print(f"[PASS] Live MongoDB check connected in {res['latency_ms']} ms (version {res['version']}).")


if __name__ == "__main__":
    run_offline_eval()
    if "--live" in sys.argv:
        run_live_eval()
