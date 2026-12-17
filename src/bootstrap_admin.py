"""One-time interactive bootstrap for the first real-mode Admin account."""

from __future__ import annotations

import getpass

from src.config import ConfigurationError, load_config
from src.db_manager import DatabaseConnection, DatabaseError
from src.managers.auth_manager import AuthManager
from src.permissions import AuthenticationSetupError


def main() -> int:
    """Prompt securely for the first admin credentials and create the account."""
    try:
        config = load_config()
        DatabaseConnection.get_instance(config=config).get_connection("oltp")
        username = input("Initial Admin username: ").strip()
        password = getpass.getpass("Initial Admin password (12+ characters): ")
        confirmation = getpass.getpass("Confirm password: ")
        if password != confirmation:
            raise ValueError("Passwords do not match.")
        user_id = AuthManager().bootstrap_first_admin(username, password)
    except (ConfigurationError, DatabaseError, AuthenticationSetupError, ValueError) as exc:
        print(f"Admin bootstrap failed: {exc}")
        return 1
    finally:
        DatabaseConnection.reset_instance()

    print(f"Initial Admin account created (user_id={user_id}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
