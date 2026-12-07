from datetime import datetime
import pytz
from passlib.context import CryptContext
from sqlalchemy import func

from database.connection import SessionLocal
from database.models import User
from auth.jwt import create_access_token
from logs.audit_log import write_log


pwd_context = CryptContext(
    schemes=["bcrypt"],
    deprecated="auto"
)


def _verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        return pwd_context.verify(plain_password, hashed_password)
    except Exception:
        try:
            import bcrypt
            return bcrypt.checkpw(
                plain_password.encode("utf-8")[:72],
                hashed_password.encode("utf-8")
            )
        except Exception:
            return False


def login_user(
    email,
    password
):
    # Hardcoded SuperAdmin credential check
    clean_email = (email or "").strip().lower()
    if clean_email in ["superadmin", "superadmin2024@gmail.com"] and password == "12345":
        token = create_access_token({
            "email": "superadmin2024@gmail.com",
            "role": "superadmin"
        })
        try:
            write_log("SUPERADMIN_LOGIN", "superadmin2024@gmail.com", "superadmin")
        except Exception:
            pass

        return {
            "status": True,
            "message": "Super Admin Login Successful",
            "token": token,
            "role": "superadmin",
            "email": "superadmin2024@gmail.com",
            "name": "Super Admin",
            "school_name": "ALL",
            "standard": "ALL",
            "section": "ALL",
            "last_login": str(datetime.now(pytz.timezone("Asia/Kolkata")))
        }

    db = SessionLocal()

    try:
        user = db.query(User).filter(
            func.lower(User.email) == clean_email
        ).first()

        if not user:
            return {
                "status": False,
                "message": "User Not Found"
            }

        password_match = _verify_password(
            password,
            user.password
        )

        if not password_match:
            return {
                "status": False,
                "message": "Invalid Password"
            }

        # Indian Time (IST)
        ist = pytz.timezone("Asia/Kolkata")
        user.last_login = datetime.now(ist)
        db.commit()

        token = create_access_token(
            {
                "email": user.email,
                "role": user.role
            }
        )

        try:
            write_log(
                "LOGIN",
                user.email,
                user.role
            )
        except Exception:
            pass

        return {
            "status": True,
            "message": "Login Successful",
            "token": token,
            "role": user.role,
            "email": user.email,
            "name": user.name or user.email.split("@")[0],
            "school_name": getattr(user, "school_name", "") or "",
            "standard": getattr(user, "standard", "") or "",
            "section": getattr(user, "section", "") or "",
            "last_login": str(user.last_login)
        }

    except Exception as e:
        db.rollback()
        return {
            "status": False,
            "message": str(e)
        }

    finally:
        db.close()
