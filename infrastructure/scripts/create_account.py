"""Create an account when public sign-up is closed.

    python -m infrastructure.scripts.create_account person@example.com "Full Name"
"""

import asyncio
import secrets
import sys

from backend.modules.security.service import register_user


async def main(email: str, full_name: str) -> None:
    password = secrets.token_urlsafe(14)
    _, workspace, _ = await register_user(email=email, password=password, full_name=full_name)
    print(f"Created {email}\nTemporary password (ask them to change it): {password}\nWorkspace: {workspace.id}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    asyncio.run(main(sys.argv[1], sys.argv[2]))
