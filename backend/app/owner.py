import argparse
import getpass
import sys
from uuid import uuid4

from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from app.core.auth import PASSWORD_HASHER
from app.core.config import database_url


def create_owner(username: str, password: str) -> None:
    if not 1 <= len(username) <= 80 or username != username.strip() or not 12 <= len(password) <= 256:
        raise ValueError("Tên đăng nhập phải có từ 1 đến 80 ký tự và mật khẩu từ 12 đến 256 ký tự.")
    engine = create_engine(database_url(maintenance=True))
    try:
        with engine.begin() as connection:
            connection.execute(text("""
                INSERT INTO users (id, username, password_hash)
                VALUES (:id, :username, :password_hash)
            """), {"id": uuid4(), "username": username, "password_hash": PASSWORD_HASHER.hash(password)})
    except IntegrityError:
        raise ValueError("Tài khoản chủ cửa hàng đã tồn tại.") from None
    finally:
        engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="Tạo tài khoản chủ cửa hàng.")
    parser.add_argument("username")
    parser.add_argument("--password-stdin", action="store_true", help="Đọc mật khẩu từ đầu vào chuẩn.")
    args = parser.parse_args()
    if args.password_stdin:
        password = sys.stdin.readline().rstrip("\r\n")
    else:
        password = getpass.getpass("Mật khẩu: ")
        if password != getpass.getpass("Nhập lại mật khẩu: "):
            parser.exit(1, "Mật khẩu không khớp.\n")
    try:
        create_owner(args.username, password)
    except ValueError as error:
        parser.exit(1, f"{error}\n")
    print("Đã tạo tài khoản chủ cửa hàng.")


if __name__ == "__main__":
    main()
