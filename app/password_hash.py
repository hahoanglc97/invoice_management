from getpass import getpass

from app.security import hash_password


def main() -> None:
    first = getpass("Password: ")
    second = getpass("Confirm password: ")
    if not first:
        raise SystemExit("Password cannot be empty.")
    if first != second:
        raise SystemExit("Passwords do not match.")
    print(f"APP_PASSWORD_HASH={hash_password(first)}")


if __name__ == "__main__":
    main()
