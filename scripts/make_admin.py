"""Grant the ADMIN role to an existing account.

Self-registration only ever creates PLAYER accounts, so the first admin is made here.
Register the account through the app first, then run (from Friendly_Neigbour_API/):

    # against the database in your environment / .env
    python -m scripts.make_admin someone@example.com

    # against a hosted database, e.g. Render's "External Database URL"
    DATABASE_URL="postgres://..." ENVIRONMENT=production SECRET_KEY=... python -m scripts.make_admin someone@example.com
"""
import asyncio
import sys

from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.modules.users.models import User, UserRole


async def make_admin(email: str, session_factory=AsyncSessionLocal) -> bool:
    """Promote the user with this email to ADMIN. Returns False if no such user exists."""
    async with session_factory() as session:
        user = (await session.execute(select(User).where(User.email == email.strip().lower()))).scalar_one_or_none()
        if user is None:
            return False
        user.role = UserRole.ADMIN
        await session.commit()
        return True


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: python -m scripts.make_admin <email>")
        return 2
    email = sys.argv[1]
    if asyncio.run(make_admin(email)):
        print(f"{email} is now an ADMIN.")
        return 0
    print(f"No account found for {email}. Register it in the app first.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
