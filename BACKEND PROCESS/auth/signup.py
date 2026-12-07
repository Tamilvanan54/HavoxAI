import re
from passlib.context import CryptContext
from sqlalchemy import func

from database.connection import SessionLocal
from database.models import User
from logs.audit_log import write_log


pwd_context = CryptContext(
    schemes=["bcrypt"],
    deprecated="auto"
)


def _hash_password(password: str) -> str:
    try:
        return pwd_context.hash(password)
    except Exception:
        import bcrypt
        return bcrypt.hashpw(password.encode("utf-8")[:72], bcrypt.gensalt()).decode("utf-8")


def create_user(
    name,
    email,
    password,
    role,
    school_name=None,
    standard=None,
    section=None
):

    db = SessionLocal()

    try:
        clean_name = (name or "").strip()
        clean_email = (email or "").strip().lower()
        clean_school = (school_name or "").strip() or None
        clean_standard = (standard or "").strip() or None
        clean_section = (section or "").strip() or None

        if not clean_name or not clean_email or not password:
            return {
                "status": False,
                "message": "Please fill all required fields"
            }

        if clean_email == "superadmin2024@gmail.com":
            return {
                "status": False,
                "message": "Super Admin accounts cannot be created via public signup!"
            }

        existing_user = db.query(User).filter(
            func.lower(User.email) == clean_email
        ).first()

        if existing_user:
            return {
                "status": False,
                "message": "User already exists with this email address!"
            }

        # Role normalize
        role = (role or "student").strip().lower()

        # Allow only student, staff, and admin
        if role not in ["student", "staff", "admin"]:
            return {
                "status": False,
                "message": "Invalid role selected"
            }

        # 1. ONE ADMIN PER SCHOOL ENFORCEMENT
        if role == "admin" and clean_school:
            common_words = {
                "school", "higher", "secondary", "matriculation", "senior",
                "public", "vidyalaya", "academy", "international", "high",
                "junior", "college", "anglo", "indian", "of", "and",
                "chennai", "coimbatore", "madurai", "trichy", "salem",
                "erode", "namakkal", "vellore", "tirunelveli", "tanjore"
            }
            norm_new = re.sub(r'[^a-zA-Z0-9]', '', clean_school.lower())
            w_new = set(re.findall(r'[a-z0-9]+', clean_school.lower())) - common_words

            existing_admins = db.query(User).filter(User.role == "admin").all()
            for ex in existing_admins:
                ex_school = (getattr(ex, "school_name", "") or "").strip()
                if ex_school:
                    norm_ex = re.sub(r'[^a-zA-Z0-9]', '', ex_school.lower())
                    w_ex = set(re.findall(r'[a-z0-9]+', ex_school.lower())) - common_words
                    is_match = (norm_new == norm_ex or norm_new in norm_ex or norm_ex in norm_new) or \
                               (w_new and w_ex and (w_new == w_ex or w_new.issubset(w_ex) or w_ex.issubset(w_new) or len(w_new.intersection(w_ex)) >= 1))
                    if is_match:
                        return {
                            "status": False,
                            "message": f"An Admin account already exists for '{ex_school}'. Only one Admin account is allowed per school."
                        }

        hashed_password = _hash_password(password)

        new_user = User(
            name=clean_name,
            email=clean_email,
            password=hashed_password,
            role=role,
            school_name=clean_school,
            standard=clean_standard,
            section=clean_section
        )

        db.add(new_user)
        db.commit()
        db.refresh(new_user)

        # Audit Log Entry
        try:
            write_log(
                "SIGNUP",
                clean_email,
                role
            )
        except Exception:
            pass

        return {
            "status": True,
            "message": "User Created Successfully"
        }

    except Exception as e:
        db.rollback()
        print(f"❌ SIGNUP ERROR: {e}")
        return {
            "status": False,
            "message": f"Signup error: {str(e)}"
        }
    finally:
        db.close()
