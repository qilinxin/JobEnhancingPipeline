"""Prepare private local Compose inputs without printing credentials."""
from pathlib import Path
import os
import secrets


def main():
    root = Path(__file__).resolve().parents[2]
    folder = root / "local/container_secrets"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError("The Compose credential directory must be an ordinary directory.")
    folder.chmod(0o700)
    for name in ("db_admin_password", "db_app_password"):
        path = folder / name
        if not path.exists():
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "w") as stream:
                stream.write(secrets.token_urlsafe(32) + "\n")
        if path.is_symlink() or not path.is_file():
            raise ValueError("A Compose credential must be a regular local file.")
        # File-backed Compose secrets retain host modes; the parent is owner-only.
        # Read-only files allow the non-root container UID to consume its secret.
        path.chmod(0o444)
    admin_password = folder / "william_password"
    if not admin_password.exists():
        descriptor = os.open(admin_password, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w") as stream:
            stream.write(secrets.token_urlsafe(32) + "\n")
    (root / "local/public_samples").mkdir(parents=True, exist_ok=True)
    (root / "local/generated_documents").mkdir(parents=True, exist_ok=True)
    (root / "local/backups").mkdir(parents=True, exist_ok=True)
    print("Private Compose inputs are ready. Existing credentials were preserved.")


if __name__ == "__main__":
    main()
