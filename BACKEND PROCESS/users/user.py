import re
from database.connection import SessionLocal
from database.models import User


def get_user_by_id(user_id):

    db = SessionLocal()

    try:
        user = db.query(User).filter(
            User.id == user_id
        ).first()

        if not user:
            return {
                "status": False,
                "message": "User Not Found"
            }

        return {
            "status": True,
            "id": user.id,
            "name": user.name,
            "email": user.email,
            "role": user.role,
            "school_name": getattr(user, "school_name", "") or "",
            "standard": getattr(user, "standard", "") or "",
            "section": getattr(user, "section", "") or "",
            "created_at": str(user.created_at) if user.created_at else None,
            "last_login": str(user.last_login) if user.last_login else None,
        }

    except Exception as e:
        return {
            "status": False,
            "message": str(e)
        }

    finally:
        db.close()


def _schools_match(s1_raw: str | None, s2_raw: str | None) -> bool:
    if not s1_raw:
        return True
    if not s2_raw:
        return False
    s1 = (s1_raw or "").strip().lower()
    s2 = (s2_raw or "").strip().lower()
    if s1 == "all":
        return True
    if s2 == "all":
        return False
    if not s1 or not s2:
        return False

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


def get_all_users(school_name=None):

    db = SessionLocal()

    try:
        users = db.query(User).all()
        result = []

        for user in users:
            u_school = getattr(user, "school_name", "") or ""

            if school_name and school_name.strip() and school_name.upper() != "ALL":
                if not _schools_match(school_name, u_school):
                    continue

            result.append(
                {
                    "id": user.id,
                    "name": user.name,
                    "email": user.email,
                    "role": user.role,
                    "school_name": u_school,
                    "standard": getattr(user, "standard", "") or "",
                    "section": getattr(user, "section", "") or ""
                }
            )

        return result

    finally:
        db.close()


def delete_user(user_id):

    db = SessionLocal()

    try:
        user = db.query(User).filter(
            User.id == user_id
        ).first()

        if not user:
            return {
                "status": False,
                "message": "User Not Found"
            }

        db.delete(user)
        db.commit()

        return {
            "status": True,
            "message": "User Deleted Successfully"
        }

    finally:
        db.close()
