import uuid
from typing import List, Optional
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.users.models import User, PlayerProfile, Sport, PlayerSportPreference, UserRole, SkillLevel


class UserRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_by_id(self, user_id: uuid.UUID) -> Optional[User]:
        stmt = (
            select(User)
            .where(User.id == user_id)
            .options(
                selectinload(User.profile).selectinload(PlayerProfile.sport_preferences).selectinload(PlayerSportPreference.sport)
            )
        )
        result = await self.session.execute(stmt)
        return result.scalars().first()

    async def get_by_email(self, email: str) -> Optional[User]:
        stmt = (
            select(User)
            .where(User.email == email.lower())
            .options(
                selectinload(User.profile).selectinload(PlayerProfile.sport_preferences).selectinload(PlayerSportPreference.sport)
            )
        )
        result = await self.session.execute(stmt)
        return result.scalars().first()

    async def create(
        self,
        email: str,
        hashed_password: str,
        full_name: str,
        phone: Optional[str] = None,
        role: UserRole = UserRole.PLAYER,
        is_guest: bool = False,
    ) -> User:
        user = User(
            email=email.lower(),
            hashed_password=hashed_password,
            full_name=full_name,
            phone=phone,
            role=role,
            is_guest=is_guest,
        )
        self.session.add(user)
        await self.session.flush()

        # Automatically initialize empty player profile
        profile = PlayerProfile(user_id=user.id)
        self.session.add(profile)
        await self.session.flush()

        await self.session.refresh(user, ["profile"])
        return user

    async def update(self, user: User, update_data: dict) -> User:
        for field, value in update_data.items():
            if value is not None and hasattr(user, field):
                setattr(user, field, value)
        await self.session.flush()
        await self.session.refresh(user)
        return user


class ProfileRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_by_user_id(self, user_id: uuid.UUID) -> Optional[PlayerProfile]:
        stmt = (
            select(PlayerProfile)
            .where(PlayerProfile.user_id == user_id)
            .options(
                selectinload(PlayerProfile.sport_preferences).selectinload(PlayerSportPreference.sport)
            )
        )
        result = await self.session.execute(stmt)
        return result.scalars().first()

    async def update(
        self,
        profile: PlayerProfile,
        bio: Optional[str] = None,
        city: Optional[str] = None,
        avatar_url: Optional[str] = None,
        preferred_side: Optional[str] = None,
        preferences_data: Optional[List[dict]] = None,
    ) -> PlayerProfile:
        if bio is not None:
            profile.bio = bio
        if city is not None:
            profile.city = city
        if avatar_url is not None:
            profile.avatar_url = avatar_url
        if preferred_side is not None:
            profile.preferred_side = preferred_side

        if preferences_data is not None:
            # Clear existing preferences
            profile.sport_preferences.clear()
            await self.session.flush()

            # Add updated preferences
            for pref in preferences_data:
                pref_obj = PlayerSportPreference(
                    sport_id=pref["sport_id"],
                    skill_level=pref.get("skill_level", SkillLevel.INTERMEDIATE),
                    primary_position=pref.get("primary_position"),
                    secondary_position=pref.get("secondary_position"),
                    strength_tags=pref.get("strength_tags") or [],
                )
                profile.sport_preferences.append(pref_obj)

        await self.session.flush()
        
        # Expire and reload profile with relationships populated
        await self.session.refresh(profile)
        stmt = (
            select(PlayerProfile)
            .where(PlayerProfile.id == profile.id)
            .options(
                selectinload(PlayerProfile.sport_preferences).selectinload(PlayerSportPreference.sport)
            )
        )
        result = await self.session.execute(stmt)
        return result.scalars().first()


class SportRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def list_all(self) -> List[Sport]:
        stmt = select(Sport).order_by(Sport.name)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def get_by_id(self, sport_id: uuid.UUID) -> Optional[Sport]:
        stmt = select(Sport).where(Sport.id == sport_id)
        result = await self.session.execute(stmt)
        return result.scalars().first()

    async def get_by_slug(self, slug: str) -> Optional[Sport]:
        stmt = select(Sport).where(Sport.slug == slug)
        result = await self.session.execute(stmt)
        return result.scalars().first()

    async def seed_default_sports(self) -> None:
        """Seed Cricket and Football if they do not exist."""
        default_sports = [
            {
                "name": "Cricket",
                "slug": "cricket",
                "description": "Cricket matches (T20, One-Day, Box Cricket)",
                "icon_url": "/icons/cricket.svg",
            },
            {
                "name": "Football",
                "slug": "football",
                "description": "Football / Soccer (5-a-side, 7-a-side, 11-a-side)",
                "icon_url": "/icons/football.svg",
            },
        ]
        for s in default_sports:
            existing = await self.get_by_slug(s["slug"])
            if not existing:
                sport = Sport(**s)
                self.session.add(sport)
        await self.session.flush()
