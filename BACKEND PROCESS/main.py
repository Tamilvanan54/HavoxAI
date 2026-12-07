from fastapi import FastAPI, HTTPException, UploadFile, File, Form
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel

from monitoring.monitoring_controller import monitoring_dashboard
from data_governance.governance_controller import get_policies

from auth.signup import create_user
from auth.login import login_user
from auth.forgot_password import forgot_password
from auth.reset_password import reset_password

from chat.update_pin import update_pin
from chat.save_chat import save_chat
from chat.get_chats import get_chats
from chat.delete_chat import delete_chat
from chat.save_message import save_message
from chat.get_messages import get_messages

from rag.rag_client import ask_rag

from feedback.get_feedback import get_feedback
from feedback.save_feedback import save_feedback
from feedback.get_feedbacks import get_all_feedbacks
from feedback.update_feedback import update_feedback_status
from feedback.correction import get_corrected_answer

from users.profile import get_profile
from users.user import (
    get_all_users,
    get_user_by_id,
    delete_user
)

from logs.log_stats import get_login_stats
from pdf.delete_pdf import delete_pdf

import os
import requests
import re

from create_tables import run_migrations

app = FastAPI()

# Auto-migrate database tables & columns on startup
run_migrations()


# ==========================
# FEEDBACK UPDATE MODEL
# ==========================

class FeedbackUpdate(BaseModel):
    modified_answer: str | None = None
    status: str | None = None


class ChatRequest(BaseModel):
    question: str


# ==========================
# CORS
# ==========================

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ==========================
# HOME
# ==========================

@app.get("/")
def home():
    return {
        "message": "School AI Backend Running"
    }


# ==========================
# SIGNUP
# ==========================

@app.post("/signup")
def signup(
    name: str,
    email: str,
    password: str,
    role: str,
    school_name: str | None = None,
    standard: str | None = None,
    section: str | None = None,
    college: str | None = None,
    department: str | None = None,
    year: str | None = None
):
    return create_user(
        name,
        email,
        password,
        role,
        school_name if school_name is not None else college,
        standard if standard is not None else department,
        section if section is not None else year
    )


# ==========================
# LOGIN
# ==========================

@app.post("/login")
def login(
    email: str,
    password: str,
):
    return login_user(
        email,
        password
    )


# ==========================
# FORGOT PASSWORD
# ==========================

@app.post("/forgot-password")
def forgot(
    email: str
):
    return forgot_password(
        email
    )


# ==========================
# RESET PASSWORD
# ==========================

@app.post("/reset-password")
def reset(
    token: str,
    new_password: str
):
    return reset_password(
        token,
        new_password
    )


# ==========================
# PROFILE
# ==========================

@app.get("/profile")
def profile(
    email: str
):
    return get_profile(
        email
    )


# ==========================
# USERS
# ==========================

@app.get("/users")
def users(school_name: str | None = None, college: str | None = None):
    return get_all_users(school_name=school_name if school_name is not None else college)


@app.get("/superadmin-overview")
def superadmin_overview():
    from database.connection import SessionLocal
    from database.models import User
    db = SessionLocal()
    try:
        all_users = db.query(User).all()

        # Calculate overall platform stats
        total_students = sum(1 for u in all_users if (u.role or "").lower() == "student")
        total_staff = sum(1 for u in all_users if (u.role or "").lower() == "staff")
        total_admins = sum(1 for u in all_users if (u.role or "").lower() == "admin")

        # Group users by school_name
        inst_map = {}
        for u in all_users:
            sch = (getattr(u, "school_name", "") or "").strip()
            if not sch or sch.upper() == "ALL":
                continue

            if sch not in inst_map:
                inst_map[sch] = {
                    "name": sch,
                    "students": 0,
                    "staff": 0,
                    "admins": 0,
                    "last_login": None,
                    "type": "School"
                }

            r = (u.role or "").lower()
            if r == "student":
                inst_map[sch]["students"] += 1
            elif r == "staff":
                inst_map[sch]["staff"] += 1
            elif r == "admin":
                inst_map[sch]["admins"] += 1

            u_last = getattr(u, "last_login", None) or getattr(u, "created_at", None)
            if u_last:
                if not inst_map[sch]["last_login"] or str(u_last) > str(inst_map[sch]["last_login"]):
                    inst_map[sch]["last_login"] = str(u_last)

        # Convert schools map to list
        schools_list = []
        idx = 1
        for name, data in inst_map.items():
            schools_list.append({
                "id": idx,
                "name": name,
                "code": f"SCH{idx:03d}",
                "type": "School",
                "plan": "Enterprise" if data["students"] > 50 else "Professional",
                "status": "Active",
                "students": data["students"],
                "staff": data["staff"],
                "admins": data["admins"],
                "lastLogin": data["last_login"] or "Recent"
            })
            idx += 1

        # Format user list for SuperAdmin table
        user_list = []
        for u in all_users:
            if (u.role or "").lower() == "superadmin":
                continue
            sch_val = getattr(u, "school_name", "") or ""
            user_list.append({
                "id": u.id,
                "name": u.name or u.email.split("@")[0],
                "email": u.email,
                "school_name": sch_val,
                "institution": sch_val or "HavoxAI Platform",
                "standard": getattr(u, "standard", "") or "",
                "section": getattr(u, "section", "") or "",
                "role": (u.role or "student").capitalize(),
                "status": "Active",
                "lastLogin": str(u.last_login) if u.last_login else "Recent"
            })

        return {
            "status": True,
            "total_institutions": len(schools_list),
            "active_institutions": len(schools_list),
            "total_students": total_students,
            "total_staff": total_staff,
            "total_admins": total_admins,
            "total_users": len(user_list),
            "institutions": schools_list,
            "users": user_list
        }
    except Exception as e:
        print(f"❌ SuperAdmin overview error: {e}")
        return {"status": False, "message": str(e)}
    finally:
        db.close()


# ==========================
# USER PROFILE BY ID (Admin)
# ==========================

@app.get("/user-profile/{user_id}")
def user_profile_by_id(user_id: int):
    return get_user_by_id(user_id)


# ==========================
# DELETE USER
# ==========================

@app.delete("/delete-user/{user_id}")
def remove_user(user_id: int):
    return delete_user(user_id)


# ==========================
# LOGS
# ==========================

@app.get("/logs")
def logs():
    return get_login_stats()


# ==========================
# MONITORING
# ==========================

@app.get("/monitoring")
def monitoring():
    return monitoring_dashboard()


# ==========================
# DATA GOVERNANCE
# ==========================

@app.get("/governance")
def governance():
    return get_policies()


# ==========================
# SAVE FEEDBACK
# ==========================

@app.post("/feedback")
def feedback(
    question: str,
    answer: str,
    feedback: str,
    reported_by: str
):
    return save_feedback(
        question,
        answer,
        feedback,
        reported_by
    )


# ==========================
# GET ALL FEEDBACKS
# ==========================

@app.get("/feedbacks")
def feedbacks():
    return get_all_feedbacks()


# ==========================
# GET SINGLE FEEDBACK
# ==========================

@app.get("/feedbacks/{feedback_id}")
def single_feedback(feedback_id: int):
    return get_feedback(feedback_id)


# ==========================
# UPDATE FEEDBACK
# ==========================

@app.put("/feedbacks/{feedback_id}")
def update_feedback(
    feedback_id: int,
    data: FeedbackUpdate
):
    return update_feedback_status(
        feedback_id,
        data.modified_answer
    )


@app.delete("/feedback/{feedback_id}")
@app.delete("/feedbacks/{feedback_id}")
def delete_feedback(feedback_id: int):
    try:
        from database.connection import SessionLocal
        from database.models import Feedback
        db = SessionLocal()
        fb = db.query(Feedback).filter(Feedback.id == feedback_id).first()
        if fb:
            db.delete(fb)
            db.commit()
            db.close()
            return {"status": True, "message": f"Feedback {feedback_id} deleted successfully"}
        db.close()
        return {"status": False, "message": "Feedback not found"}
    except Exception as e:
        return {"status": False, "message": str(e)}


# ==========================
# UPLOAD PDF
# ==========================

@app.post("/upload-pdf")
async def upload_pdf(
    pdf: UploadFile = File(...),
    school_name: str | None = Form(None),
    standard: str | None = Form(None),
    section: str | None = Form(None),
    college: str | None = Form(None),
    department: str | None = Form(None),
    year: str | None = Form(None),
    uploaded_by: str = Form(None)
):
    import fitz  # PyMuPDF

    final_school = (school_name if school_name is not None else college) or "ALL"
    final_standard = (standard if standard is not None else department) or "ALL"
    final_section = (section if section is not None else year) or "ALL"

    page_count = 0
    safe_filename = "document.pdf"

    try:
        # 1. File extension validation
        if not pdf.filename or not pdf.filename.lower().endswith(".pdf"):
            return {
                "status": False,
                "message": "Invalid file type. Only PDF documents (.pdf) are allowed.",
                "filename": pdf.filename
            }

        # 2. Filename sanitization
        clean_base = re.sub(r'[^a-zA-Z0-9_.-]', '_', os.path.basename(pdf.filename))
        school_clean = re.sub(r'[^a-zA-Z0-9]', '', final_school or "ALL")
        std_clean = re.sub(r'[^a-zA-Z0-9]', '', final_standard or "ALL")
        sec_clean = re.sub(r'[^a-zA-Z0-9]', '', final_section or "ALL")

        if school_clean != "ALL" and std_clean != "ALL" and sec_clean != "ALL":
            safe_filename = f"{school_clean}_{std_clean}_{sec_clean}_{clean_base}"
        elif school_clean != "ALL" and std_clean != "ALL":
            safe_filename = f"{school_clean}_{std_clean}_{clean_base}"
        elif std_clean != "ALL" and sec_clean != "ALL":
            safe_filename = f"{std_clean}_{sec_clean}_{clean_base}"
        else:
            safe_filename = clean_base

        content = await pdf.read()

        # 3. File size validation (Max 50MB)
        if len(content) == 0:
            return {
                "status": False,
                "message": "The uploaded PDF file is empty (0 bytes).",
                "filename": safe_filename
            }
        if len(content) > 50 * 1024 * 1024:
            return {
                "status": False,
                "message": "File size exceeds the 50MB limit.",
                "filename": safe_filename
            }

        # 4. Scanned & digital PDF check - accept all readable PDF documents
        try:
            doc = fitz.open(stream=content, filetype="pdf")
            page_count = len(doc)
            doc.close()
            print(f"ℹ️ PDF accepted: {safe_filename} ({page_count} pages)")
        except Exception as e:
            print(f"⚠️ PDF inspection note: {e}")

        if not os.path.exists("uploads"):
            os.makedirs("uploads")

        file_path = f"uploads/{safe_filename}"
        with open(file_path, "wb") as buffer:
            buffer.write(content)
        print(f"✅ Saved to backend uploads: {os.path.abspath(file_path)}")

        # Save directly to RAG PROCESS data folder
        backend_dir = os.path.abspath(os.path.dirname(__file__))
        rag_data_dir = os.path.abspath(os.path.join(backend_dir, "..", "RAG PROCESS", "data"))

        if not os.path.exists(rag_data_dir):
            os.makedirs(rag_data_dir)

        rag_file_path = os.path.join(rag_data_dir, safe_filename)
        try:
            with open(rag_file_path, "wb") as rag_buffer:
                rag_buffer.write(content)
            print(f"✅ Saved to RAG data: {rag_file_path}")
        except Exception as e:
            print(f"❌ Failed to save to RAG data: {e}")

        # Save record to database if available
        try:
            from database.connection import SessionLocal
            from database.models import PDFDocument, User
            db = SessionLocal()

            # If school_name is ALL or not set, look up uploader's school_name
            if (not final_school or final_school == "ALL") and uploaded_by:
                u = db.query(User).filter(User.email == uploaded_by).first()
                if u and u.school_name:
                    final_school = u.school_name

            existing = db.query(PDFDocument).filter(PDFDocument.filename == safe_filename).first()
            if existing:
                existing.original_name = pdf.filename
                existing.school_name = final_school or "ALL"
                existing.standard = final_standard or "ALL"
                existing.section = final_section or "ALL"
                existing.uploaded_by = uploaded_by
            else:
                pdf_doc = PDFDocument(
                    filename=safe_filename,
                    original_name=pdf.filename,
                    school_name=final_school or "ALL",
                    standard=final_standard or "ALL",
                    section=final_section or "ALL",
                    uploaded_by=uploaded_by
                )
                db.add(pdf_doc)
            db.commit()
            db.close()
        except Exception as db_err:
            print(f"⚠️ DB PDF Record note: {db_err}")

        # Trigger ingest on RAG service synchronously so RAG indexing completes before return
        try:
            print(f"⏳ Calling RAG ingest for {safe_filename}...")
            resp = requests.post(
                "http://127.0.0.1:8001/api/ingest",
                json={
                    "filename": safe_filename,
                    "school_name": final_school,
                    "standard": final_standard,
                    "section": final_section
                },
                timeout=120
            )
            if resp.status_code == 200:
                print(f"✅ RAG ingest success for {safe_filename}: {resp.json()}")
            else:
                print(f"⚠️ RAG ingest response: {resp.status_code} {resp.text}")
        except Exception as e:
            print(f"⚠️ RAG ingest error for {safe_filename}: {e}")

        return {
            "status": True,
            "message": f"PDF Uploaded successfully for {final_school} - {final_standard} - {final_section}!",
            "filename": safe_filename,
            "school_name": final_school,
            "standard": final_standard,
            "section": final_section,
            "pages": page_count,
            "ingested": True
        }

    except Exception as exc:
        print(f"❌ upload_pdf exception: {exc}")
        return {
            "status": False,
            "message": f"Upload processing error: {str(exc)}",
            "filename": safe_filename
        }


def _norm_school(c: str | None) -> str:
    if not c:
        return "ALL"
    s = re.sub(r'[^a-zA-Z0-9]', '', str(c)).upper()
    return s if s else "ALL"


def _norm_standard(d: str | None) -> str:
    if not d:
        return "ALL"
    s = str(d).strip().upper()
    if s == "ALL":
        return "ALL"
    m = re.search(r'\b(1[0-2]|[1-9])(?:ST|ND|RD|TH)?\b', s)
    if m:
        return f"STD_{m.group(1)}"
    return re.sub(r'[^A-Z0-9]', '', s) or "ALL"


def _norm_section(y: str | None) -> str:
    if not y:
        return "ALL"
    s = str(y).strip().upper()
    if s == "ALL":
        return "ALL"
    m = re.search(r'\b([A-D])\b', s)
    if m:
        return m.group(1)
    return s


def _schools_match(s1_raw: str | None, s2_raw: str | None) -> bool:
    if not s1_raw or s1_raw.strip().upper() == "ALL":
        return True
    if not s2_raw or s2_raw.strip().upper() == "ALL":
        return False
    s1 = s1_raw.strip().lower()
    s2 = s2_raw.strip().lower()

    norm1 = re.sub(r'[^a-zA-Z0-9]', '', s1)
    norm2 = re.sub(r'[^a-zA-Z0-9]', '', s2)
    if norm1 == norm2 or norm1 in norm2 or norm2 in norm1:
        return True

    common_words = {
        "school", "higher", "secondary", "matriculation", "senior",
        "public", "vidyalaya", "academy", "international", "high",
        "junior", "college", "anglo", "indian", "of", "and",
        "chennai", "coimbatore", "madurai", "trichy", "salem",
        "erode", "namakkal", "vellore", "tirunelveli", "tanjore"
    }
    w1 = set(re.findall(r'[a-z0-9]+', s1)) - common_words
    w2 = set(re.findall(r'[a-z0-9]+', s2)) - common_words

    if w1 and w2 and (w1 == w2 or w1.issubset(w2) or w2.issubset(w1) or len(w1.intersection(w2)) >= 1):
        return True

    return False


def _standards_match(d1: str | None, d2: str | None) -> bool:
    if not d1 or d1.strip().upper() == "ALL":
        return True
    if not d2 or d2.strip().upper() == "ALL":
        return True
    s1 = _norm_standard(d1)
    s2 = _norm_standard(d2)
    if not s1 or not s2 or s1 == "ALL" or s2 == "ALL":
        return True
    return s1 == s2


def _sections_match(y1: str | None, y2: str | None) -> bool:
    if not y1 or y1.strip().upper() == "ALL":
        return True
    if not y2 or y2.strip().upper() == "ALL":
        return True
    s1 = _norm_section(y1)
    s2 = _norm_section(y2)
    if not s1 or not s2 or s1 == "ALL" or s2 == "ALL":
        return True
    return s1 == s2


# ==========================
# GET PDFS
# ==========================

@app.get("/pdfs")
def get_pdfs(
    school_name: str | None = None,
    standard: str | None = None,
    section: str | None = None,
    college: str | None = None,
    department: str | None = None,
    year: str | None = None,
    role: str | None = None
):
    final_school = school_name if school_name is not None else college
    final_standard = standard if standard is not None else department
    final_section = section if section is not None else year

    try:
        backend_dir = os.path.abspath(os.path.dirname(__file__))
        search_dirs = [
            os.path.join(backend_dir, "uploads"),
            os.path.join(backend_dir, "..", "uploads"),
            os.path.join(backend_dir, "..", "RAG PROCESS", "data"),
            "uploads",
            "/root/HALLOW.AI/uploads",
            "/root/HALLOW.AI/BACKEND PROCESS/uploads",
            "/root/HALLOW.AI/RAG PROCESS/data"
        ]

        all_files_set = set()
        for d in search_dirs:
            if os.path.exists(d):
                try:
                    for f in os.listdir(d):
                        if f.endswith(".pdf"):
                            all_files_set.add(f)
                except Exception:
                    pass

        all_files = list(all_files_set)

        # Query database for school_name, standard & section metadata if available
        db_metadata = {}
        try:
            from database.connection import SessionLocal
            from database.models import PDFDocument
            db = SessionLocal()
            docs = db.query(PDFDocument).all()
            for doc in docs:
                db_metadata[doc.filename] = {
                    "school_name": getattr(doc, "school_name", "ALL") or "ALL",
                    "standard": getattr(doc, "standard", "ALL") or "ALL",
                    "section": getattr(doc, "section", "ALL") or "ALL",
                    "original_name": doc.original_name
                }
            db.close()
        except Exception as db_err:
            print(f"⚠️ DB PDF metadata fetch note: {db_err}")

        structured_files = []
        for fname in all_files:
            info = db_metadata.get(fname, {})
            doc_school = info.get("school_name") or "ALL"
            doc_std = info.get("standard") or "ALL"
            doc_sec = info.get("section") or "ALL"

            if doc_school == "ALL" or doc_std == "ALL" or doc_sec == "ALL":
                try:
                    import sys
                    rag_path = os.path.abspath(os.path.join(backend_dir, "..", "RAG PROCESS"))
                    if rag_path not in sys.path:
                        sys.path.insert(0, rag_path)
                    from main import parse_pdf_school_standard_section
                    ps, pstd, psec = parse_pdf_school_standard_section(fname)
                    if doc_school == "ALL":
                        doc_school = ps
                    if doc_std == "ALL":
                        doc_std = pstd
                    if doc_sec == "ALL":
                        doc_sec = psec
                except Exception:
                    pass

            # 1. Filtering by School Name for ALL users
            if final_school and final_school.strip() and final_school.upper() != "ALL":
                if not _schools_match(final_school, doc_school):
                    continue

            # 2. Filtering for Students (Standard & Section)
            if role == "student":
                if final_standard and not _standards_match(final_standard, doc_std):
                    continue
                if final_section and not _sections_match(final_section, doc_sec):
                    continue

            structured_files.append({
                "filename": fname,
                "school_name": doc_school,
                "standard": doc_std,
                "section": doc_sec
            })

        file_names = [item["filename"] for item in structured_files]

        return {
            "status": True,
            "files": file_names,
            "details": structured_files
        }
    except Exception as exc:
        print(f"❌ Error in get_pdfs: {exc}")
        return {
            "status": True,
            "files": [],
            "details": []
        }


# ==========================
# FEEDBACK CORRECTION API
# ==========================

@app.get("/feedback-correction")
def feedback_correction(question: str):
    return get_corrected_answer(question)


# ==========================
# DELETE PDF
# ==========================

@app.delete("/delete-pdf")
def remove_pdf(filename: str):
    res = delete_pdf(filename)
    try:
        requests.post(
            "http://127.0.0.1:8001/api/delete-doc",
            json={"filename": filename},
            timeout=10
        )
    except Exception as e:
        print(f"Failed to trigger RAG doc deletion: {e}")
    return res


# ==========================
# VIEW PDF
# ==========================

@app.get("/view-pdf/{filename}")
def view_pdf(filename: str):
    backend_dir = os.path.abspath(os.path.dirname(__file__))
    search_dirs = [
        os.path.join(backend_dir, "uploads"),
        os.path.join(backend_dir, "..", "uploads"),
        os.path.join(backend_dir, "..", "RAG PROCESS", "data"),
        "uploads",
        "/root/HALLOW.AI/uploads",
        "/root/HALLOW.AI/BACKEND PROCESS/uploads",
        "/root/HALLOW.AI/RAG PROCESS/data"
    ]
    for d in search_dirs:
        fp = os.path.join(d, filename)
        if os.path.exists(fp):
            return FileResponse(path=fp, media_type="application/pdf", filename=filename)

    raise HTTPException(status_code=404, detail="File not found")


# ===== CHAT ENDPOINTS =====

@app.post("/save-chat")
def create_chat(
    email: str,
    title: str
):
    return save_chat(
        email,
        title
    )


@app.get("/get-chats")
def load_chats(
    email: str
):
    return get_chats(
        email
    )


@app.delete("/delete-chat")
def remove_chat(
    chat_id: int
):
    return delete_chat(
        chat_id
    )


@app.post("/save-message")
def create_message(
    session_id: int,
    sender: str,
    message: str,
):
    return save_message(
        session_id,
        sender,
        message
    )


@app.get("/get-messages")
def load_messages(
    session_id: int
):
    return get_messages(
        session_id
    )


@app.put("/pin-chat")
def pin_chat(chat_id: int):
    return update_pin(chat_id)


# ==========================
# RAG CHAT
# ==========================

@app.post("/chat")
def chat(data: ChatRequest):
    return ask_rag(
        data.question
    )
