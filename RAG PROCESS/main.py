import glob
import os
import re
import sys
import time
import json
import warnings
from contextlib import asynccontextmanager

import fitz  # PyMuPDF
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse, JSONResponse
from pydantic import BaseModel, Field

from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_ollama import OllamaEmbeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.rag_engine import RAGEngine, EXACT_REFUSAL_MESSAGE
from app.spelling import extract_pdf_vocabulary

# Suppress minor warnings for cleaner terminal output
os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"
os.environ["TOKENIZERS_PARALLELISM"] = "false"
warnings.filterwarnings("ignore")

load_dotenv()

from functools import lru_cache

# Global RAG Engine instance
engine: RAGEngine | None = None
CHROMA_PERSIST_DIR = "./chroma_db"


@lru_cache(maxsize=500)
def parse_pdf_school_standard_section(file_name: str) -> tuple[str, str, str]:
    """Parse school_name, standard, and section metadata from database or filename."""
    base_name = os.path.basename(file_name)
    school = "ALL"
    std = "ALL"
    sec = "ALL"

    try:
        backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "BACKEND PROCESS"))
        if backend_dir not in sys.path:
            sys.path.insert(0, backend_dir)
        from database.connection import SessionLocal
        from database.models import PDFDocument, User
        db = SessionLocal()
        doc = db.query(PDFDocument).filter((PDFDocument.filename == base_name) | (PDFDocument.original_name == base_name)).first()
        if doc:
            school = getattr(doc, "school_name", "ALL") or "ALL"
            std = getattr(doc, "standard", "ALL") or "ALL"
            sec = getattr(doc, "section", "ALL") or "ALL"
            if (school == "ALL" or not school) and getattr(doc, "uploaded_by", None):
                u = db.query(User).filter(User.email == doc.uploaded_by).first()
                if u and getattr(u, "school_name", None):
                    school = u.school_name
        db.close()
    except Exception:
        pass

    if std == "ALL" or sec == "ALL":
        parts = base_name.split("_")
        for p in parts:
            p_low = p.lower()
            if std == "ALL":
                m_std = re.search(r'\b(1[0-2]|[1-9])(?:st|nd|rd|th)?\s*(?:standard|std|class)?\b', p_low)
                if m_std and ("standard" in p_low or "std" in p_low or "class" in p_low or re.fullmatch(r'(1[0-2]|[1-9])(?:st|nd|rd|th)', p_low)):
                    num = int(m_std.group(1))
                    suffix = {1: "st", 2: "nd", 3: "rd"}.get(num if num < 20 else num % 10, "th")
                    if num in (11, 12):
                        suffix = "th"
                    std = f"{num}{suffix} Standard"
            if sec == "ALL":
                if p.upper() in ["A", "B", "C", "D"]:
                    sec = p.upper()

    return school, std, sec


parse_pdf_college_dept_year = parse_pdf_school_standard_section


def extract_pdf_documents(pdf_path: str) -> list[Document]:
    """Extract text page-by-page using PyMuPDF (fitz) with PyPDF2 and Tesseract OCR fallbacks."""
    import io
    from PIL import Image

    documents = []
    file_name = os.path.basename(pdf_path)
    school_meta, std_meta, sec_meta = parse_pdf_school_standard_section(file_name)

    try:
        doc = fitz.open(pdf_path)
        for page_num in range(len(doc)):
            page = doc[page_num]
            text = page.get_text("text").strip()

            # Fallback 1: get_text("blocks") if standard get_text is sparse
            if not text or len(text) < 15:
                try:
                    blocks = page.get_text("blocks")
                    block_texts = [b[4].strip() for b in blocks if len(b) > 4 and b[4].strip()]
                    if block_texts:
                        text = "\n".join(block_texts)
                except Exception:
                    pass

            # Fallback 2: PyPDF2 fallback
            if not text or len(text) < 15:
                try:
                    import PyPDF2
                    with open(pdf_path, "rb") as f_pdf:
                        reader = PyPDF2.PdfReader(f_pdf)
                        if page_num < len(reader.pages):
                            p_text = reader.pages[page_num].extract_text()
                            if p_text and p_text.strip():
                                text = p_text.strip()
                except Exception:
                    pass

            # Fallback 3: Fast Tesseract OCR for scanned image pages
            if not text or len(text) < 15:
                try:
                    pix = page.get_pixmap(dpi=150)
                    img_bytes = pix.tobytes("png")
                    img = Image.open(io.BytesIO(img_bytes))
                    import pytesseract
                    ocr_text = pytesseract.image_to_string(img).strip()
                    if ocr_text:
                        text = ocr_text
                except Exception:
                    pass

            if text and text.strip():
                documents.append(
                    Document(
                        page_content=text,
                        metadata={
                            "source": file_name,
                            "page": page_num + 1,
                            "school_name": school_meta,
                            "standard": std_meta,
                            "section": sec_meta
                        },
                    )
                )
        doc.close()
        print(f"   ✓ Extracted {len(documents)} pages from {file_name} [School: {school_meta}, Standard: {std_meta}, Section: {sec_meta}]")
    except Exception as e:
        print(f"⚠️ Error extracting PDF text from {pdf_path}: {e}")
    return documents


GLOBAL_SPLIT_DOCS: list[Document] = []
GLOBAL_PDF_VOCAB: set[str] = set()


def load_all_pdfs(force_reload: bool = False) -> tuple[list[Document], set[str]]:
    """Find and chunk all PDFs inside ./data and uploads folders with in-memory caching."""
    global GLOBAL_SPLIT_DOCS, GLOBAL_PDF_VOCAB
    if GLOBAL_SPLIT_DOCS and not force_reload:
        return GLOBAL_SPLIT_DOCS, GLOBAL_PDF_VOCAB

    base_dir = os.path.abspath(os.path.dirname(__file__))
    search_dirs = [
        os.path.join(base_dir, "data"),
        os.path.join(base_dir, "uploads"),
        os.path.join(base_dir, "..", "uploads"),
        os.path.join(base_dir, "..", "data"),
        os.path.join(base_dir, "..", "BACKEND PROCESS", "uploads"),
        os.path.join(base_dir, "..", "BACKEND PROCESS", "data"),
        "/root/HALLOW.AI/data",
        "/root/HALLOW.AI/uploads",
        "/root/HALLOW.AI/BACKEND PROCESS/uploads",
        "/root/HALLOW.AI/RAG PROCESS/data"
    ]
    pdf_files = []
    seen_basenames = set()

    for d in search_dirs:
        if os.path.exists(d):
            found = glob.glob(os.path.join(d, "*.pdf")) + glob.glob(os.path.join(d, "**/*.pdf"), recursive=True)
            for f in found:
                bname = os.path.basename(f)
                if bname not in seen_basenames:
                    seen_basenames.add(bname)
                    pdf_files.append(f)

    if not pdf_files:
        print("❌ No PDF files found in search directories!")
        GLOBAL_SPLIT_DOCS = []
        GLOBAL_PDF_VOCAB = set()
        return [], set()

    print(f"📄 Found {len(pdf_files)} PDF documents: {[os.path.basename(f) for f in pdf_files]}")

    text_splitter = RecursiveCharacterTextSplitter(
        chunk_size=600,
        chunk_overlap=120,
        separators=["\n\n", "\n", ". ", " ", ""],
    )

    split_docs = []
    raw_page_docs = []
    print("\n⏳ Auto-indexing all available documents...")
    for pdf_path in pdf_files:
        try:
            page_docs = extract_pdf_documents(pdf_path)
            raw_page_docs.extend(page_docs)
            file_name = os.path.basename(pdf_path)
            for page_doc in page_docs:
                chunks = text_splitter.split_documents([page_doc])
                split_docs.extend(chunks)
            print(f"   ✓ Extracted raw text: {file_name}")
        except Exception as e:
            print(f"   ❌ Error loading '{pdf_path}': {e}")

    pdf_vocab = extract_pdf_vocabulary(raw_page_docs)
    print(f"   ✂️ Split documents into {len(split_docs)} balanced chunks. Vocabulary size: {len(pdf_vocab)} terms.")

    GLOBAL_SPLIT_DOCS = split_docs
    GLOBAL_PDF_VOCAB = pdf_vocab
    return split_docs, pdf_vocab


def build_unified_vectorstore() -> tuple[Chroma | None, set[str]]:
    """Build or refresh persistent Chroma vector store with fast embeddings."""
    print("\n⏳ Initializing embeddings for vector database...")
    try:
        try:
            from langchain_huggingface import HuggingFaceEmbeddings
        except ImportError:
            from langchain_community.embeddings import HuggingFaceEmbeddings

        embeddings = HuggingFaceEmbeddings(
            model_name="all-MiniLM-L6-v2",
            encode_kwargs={"normalize_embeddings": True}
        )
        print("⚡ Using HuggingFace all-MiniLM-L6-v2 local embeddings.")
    except Exception as e:
        print(f"⚠️ Fast HuggingFaceEmbeddings unavailable ({e}). Falling back to OllamaEmbeddings...")
        embeddings = OllamaEmbeddings(model="qwen2.5:1.5b")

    docs, pdf_vocab = load_all_pdfs(force_reload=True)

    vectorstore = Chroma(
        persist_directory=CHROMA_PERSIST_DIR,
        embedding_function=embeddings,
    )

    try:
        col = vectorstore._collection
        existing_data = col.get(include=["metadatas"])
        indexed_sources = set()
        if existing_data and "metadatas" in existing_data and existing_data["metadatas"]:
            for meta in existing_data["metadatas"]:
                if meta and "source" in meta:
                    indexed_sources.add(meta["source"])

        disk_sources = {doc.metadata.get("source") for doc in docs if doc.metadata.get("source")}
        missing_docs = [doc for doc in docs if doc.metadata.get("source") not in indexed_sources]
        stale_sources = indexed_sources - disk_sources

        if stale_sources:
            print(f"🧹 Purging {len(stale_sources)} deleted PDFs from Chroma vectorstore: {list(stale_sources)}")
            for stale in stale_sources:
                try:
                    col.delete(where={"source": stale})
                    print(f"   ✓ Purged chunks for deleted file: {stale}")
                except Exception as stale_err:
                    print(f"   ⚠️ Stale purge note for '{stale}': {stale_err}")
            indexed_sources -= stale_sources

        if not missing_docs and not stale_sources and col.count() > 0:
            print(f"✅ Vector database up-to-date with {col.count()} chunks from {len(indexed_sources)} PDFs: {list(indexed_sources)}")
            return vectorstore, pdf_vocab

        if missing_docs:
            missing_sources = {doc.metadata.get("source") for doc in missing_docs}
            print(f"⏳ Syncing vectorstore: Embedding {len(missing_docs)} chunks from missing PDFs: {list(missing_sources)}...")
            batch_size = 100
            total_missing = len(missing_docs)
            for i in range(0, total_missing, batch_size):
                batch = missing_docs[i : i + batch_size]
                try:
                    vectorstore.add_documents(documents=batch)
                    print(f"   ✓ Indexed chunks {i + 1} to {min(i + batch_size, total_missing)} / {total_missing}")
                except Exception as batch_err:
                    print(f"   ❌ Batch embedding note: {batch_err}")

    except Exception as check_err:
        print(f"⚠️ Vectorstore sync note: {check_err}")

    try:
        chunk_count = vectorstore._collection.count()
        print(f"✅ Vector database initialized with {chunk_count} document chunks!")
    except Exception:
        pass
    return vectorstore, pdf_vocab


@asynccontextmanager
async def lifespan(app_instance: FastAPI):
    global engine
    print("⏳ Starting RAG Engine Microservice...")

    def _async_init():
        global engine
        try:
            print("⏳ Loading Vectorstore & RAG Engine in background thread...")
            vectorstore, pdf_vocab = build_unified_vectorstore()
            model_name = os.getenv("RAG_MODEL_NAME", "qwen2.5:1.5b")
            if vectorstore:
                engine = RAGEngine(
                    vectorstore=vectorstore,
                    model_name=model_name,
                    model_kwargs={
                        "keep_alive": "24h",
                        "options": {
                            "num_gpu": 0,
                            "temperature": 0.0,
                            "num_predict": 512,
                            "num_ctx": 2048,
                            "num_thread": 4,
                            "top_k": 5,
                            "top_p": 0.5
                        }
                    }
                )
                engine.pdf_vocabulary = pdf_vocab
                print("✅ RAG Engine Microservice is fully ready and online!")
        except Exception as err:
            print(f"❌ Async RAG initialization error: {err}")

    import threading
    threading.Thread(target=_async_init, daemon=True).start()

    yield
    print("👋 Shutting down RAG Engine Microservice...")


app = FastAPI(title="RAG Microservice API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

from typing import Any


class QueryRequest(BaseModel):
    query: str = Field(..., examples=["What is Photosynthesis?"])
    model_name: str | None = Field(default="qwen2.5:1.5b")
    history: Any | None = None
    school_name: str | None = None
    standard: str | None = None
    section: str | None = None
    college: str | None = None
    department: str | None = None
    year: str | None = None
    role: str | None = None


class IngestRequest(BaseModel):
    filename: str | None = None


class DeleteDocRequest(BaseModel):
    filename: str


def reload_vectorstore():
    """Rebuild Chroma vector store to reflect current PDFs in ./data folder."""
    global engine
    print("⏳ Rebuilding vector store from current documents in ./data...")

    try:
        try:
            from langchain_huggingface import HuggingFaceEmbeddings
        except ImportError:
            from langchain_community.embeddings import HuggingFaceEmbeddings

        embeddings = HuggingFaceEmbeddings(
            model_name="all-MiniLM-L6-v2",
            encode_kwargs={"normalize_embeddings": True}
        )
    except Exception:
        embeddings = OllamaEmbeddings(model="nomic-embed-text")

    docs, pdf_vocab = load_all_pdfs(force_reload=True)

    vectorstore = Chroma(
        persist_directory=CHROMA_PERSIST_DIR,
        embedding_function=embeddings,
    )

    # Atomically clear existing collection documents safely without file lock errors
    try:
        col = vectorstore._collection
        existing_data = col.get()
        if existing_data and "ids" in existing_data and len(existing_data["ids"]) > 0:
            col.delete(ids=existing_data["ids"])
            print(f"🧹 Cleared {len(existing_data['ids'])} existing chunks from vectorstore.")
    except Exception as clear_err:
        print(f"⚠️ Collection clear note: {clear_err}")

    if docs:
        batch_size = 100
        total_docs = len(docs)
        print(f"⏳ Embedding {total_docs} document chunks into Chroma...")
        for i in range(0, total_docs, batch_size):
            batch = docs[i : i + batch_size]
            try:
                vectorstore.add_documents(documents=batch)
                print(f"   ✓ Indexed chunks {i + 1} to {min(i + batch_size, total_docs)} / {total_docs}")
            except Exception as batch_err:
                print(f"   ❌ Batch embedding note: {batch_err}")

    if engine:
        engine.vectorstore = vectorstore
        engine.pdf_vocabulary = pdf_vocab
    else:
        engine = RAGEngine(vectorstore=vectorstore, model_name=os.getenv("RAG_MODEL_NAME", "qwen2.5:1.5b"))
        engine.pdf_vocabulary = pdf_vocab

    chunk_count = vectorstore._collection.count()
    print(f"✅ Vector database successfully updated with {chunk_count} document chunks.")
    return chunk_count


@app.get("/health")
def health_check():
    """Health check endpoint to verify engine readiness."""
    return {"status": "ok", "engine_ready": engine is not None}


@app.post("/api/ingest")
def handle_ingest(request: IngestRequest | None = None):
    """Ingest newly uploaded documents into Chroma vectorstore synchronously so RAG is immediately ready."""
    global engine
    try:
        parse_pdf_school_standard_section.cache_clear()
    except Exception:
        pass
    print("⏳ Synchronous document indexing started for immediate RAG availability...")
    try:
        chunks = reload_vectorstore()
        print(f"✅ Document indexing complete! RAG ready with {chunks} chunks.")
        return {"status": "success", "message": f"Document indexing complete with {chunks} chunks"}
    except Exception as err:
        print(f"❌ Indexing error: {err}")
        return {"status": "error", "message": str(err)}


@app.post("/api/delete-doc")
def handle_delete_doc(request: DeleteDocRequest):
    """Remove a document from all directories, clear caches, and purge its chunks from Chroma vectorstore."""
    global engine, GLOBAL_SPLIT_DOCS, GLOBAL_PDF_VOCAB
    try:
        parse_pdf_school_standard_section.cache_clear()
    except Exception:
        pass

    filename = request.filename
    print(f"🗑️ Deleting document from RAG: {filename}")

    # 1. Remove physical files from all search directories
    base_dir = os.path.abspath(os.path.dirname(__file__))
    search_dirs = [
        os.path.join(base_dir, "data"),
        os.path.join(base_dir, "uploads"),
        os.path.join(base_dir, "..", "uploads"),
        os.path.join(base_dir, "..", "data"),
        os.path.join(base_dir, "..", "BACKEND PROCESS", "uploads"),
        "/root/HALLOW.AI/data",
        "/root/HALLOW.AI/uploads",
        "/root/HALLOW.AI/BACKEND PROCESS/uploads",
        "/root/HALLOW.AI/RAG PROCESS/data"
    ]

    for d in search_dirs:
        if os.path.exists(d):
            try:
                for f in os.listdir(d):
                    if f == filename or f.endswith(filename) or filename.endswith(f):
                        fp = os.path.join(d, f)
                        try:
                            os.remove(fp)
                            print(f"✓ Removed file '{fp}'")
                        except Exception as e:
                            print(f"⚠️ Failed to delete '{fp}': {e}")
            except Exception:
                pass

    # 2. Purge vectors directly from Chroma collection
    if engine and engine.vectorstore:
        try:
            col = engine.vectorstore._collection
            try:
                col.delete(where={"source": filename})
                print(f"✓ Purged Chroma collection vectors for source='{filename}'")
            except Exception:
                pass
            try:
                col.delete(where={"filename": filename})
            except Exception:
                pass
        except Exception as purge_err:
            print(f"⚠️ Chroma collection purge note: {purge_err}")

    # 3. Purge in-memory split docs
    GLOBAL_SPLIT_DOCS = [doc for doc in GLOBAL_SPLIT_DOCS if doc.metadata.get("source") != filename]

    chunks_count = reload_vectorstore()
    return {"status": "success", "message": f"Deleted {filename} and purged vectorstore", "remaining_chunks": chunks_count}


@app.post("/api/query")
def handle_query(request: QueryRequest):
    """Standard synchronized RAG response returning full structured response metadata."""
    if not engine:
        raise HTTPException(status_code=503, detail="RAG Engine is not initialized")

    if request.model_name:
        engine.set_model(request.model_name)

    # Collect SSE output generator into structured JSON
    events = list(engine.query_stream_sse(
        request.query,
        history=request.history,
        school_name=request.school_name if request.school_name is not None else request.college,
        standard=request.standard if request.standard is not None else request.department,
        section=request.section if request.section is not None else request.year,
        role=request.role
    ))

    # Parse final event data
    final_data = {}
    for event_str in reversed(events):
        if "event: final" in event_str:
            data_line = [l for l in event_str.split("\n") if l.startswith("data: ")][0]
            final_data = json.loads(data_line.replace("data: ", ""))
            break

    if not final_data:
        final_data = {
            "answer": EXACT_REFUSAL_MESSAGE,
            "sources": [],
            "confidence": "refused",
            "refusal_reason": "unknown_error",
            "corrected_query": None
        }

    return JSONResponse(content=final_data)


@app.post("/api/query/stream")
@app.post("/api/query/sse")
def handle_query_stream(request: QueryRequest):
    """SSE streaming endpoint returning status, meta, tokens, and final response metadata."""
    global engine
    if not engine:
        print("⚡ Creating instant lightweight RAG engine for stream request...")
        engine = RAGEngine(vectorstore=None, model_name=os.getenv("RAG_MODEL_NAME", "qwen2.5:1.5b"))

    if request.model_name and engine:
        engine.set_model(request.model_name)

    return StreamingResponse(
        engine.query_stream_sse(
            request.query,
            history=request.history,
            school_name=request.school_name if request.school_name is not None else request.college,
            standard=request.standard if request.standard is not None else request.department,
            section=request.section if request.section is not None else request.year,
            role=request.role
        ),
        media_type="text/event-stream",
        headers={
            "X-Accel-Buffering": "no",
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive"
        }
    )


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8001, reload=False)
