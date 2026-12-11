from getpass import getpass

from app.security import hash_password


def main() -> None:
    first = getpass("Mật khẩu: ")
    second = getpass("Nhập lại mật khẩu: ")
    if not first:
        raise SystemExit("Mật khẩu không được để trống.")
    if first != second:
        raise SystemExit("Hai mật khẩu không khớp.")
    print(f"APP_PASSWORD_HASH={hash_password(first)}")


if __name__ == "__main__":
    main()
