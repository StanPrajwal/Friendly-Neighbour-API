import uuid
from typing import List, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.exceptions import EntityNotFoundException
from app.modules.users.models import User, PlayerProfile, Sport
from app.modules.users.repository import UserRepository, ProfileRepository, SportRepository
from app.modules.users.schemas import PlayerProfileUpdate, UserUpdate


class UserService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.user_repo = UserRepository(session)

    async def get_user_by_id(self, user_id: uuid.UUID) -> User:
        user = await self.user_repo.get_by_id(user_id)
        if not user:
            raise EntityNotFoundException("User", user_id)
        return user

    async def update_user(self, user: User, payload: UserUpdate) -> User:
        updated = await self.user_repo.update(user, payload.model_dump(exclude_unset=True))
        await self.session.commit()
        return updated


class ProfileService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.profile_repo = ProfileRepository(session)
        self.sport_repo = SportRepository(session)

    async def get_profile(self, user_id: uuid.UUID) -> PlayerProfile:
        profile = await self.profile_repo.get_by_user_id(user_id)
        if not profile:
            raise EntityNotFoundException("PlayerProfile for user", user_id)
        return profile

    async def update_profile(self, user_id: uuid.UUID, payload: PlayerProfileUpdate) -> PlayerProfile:
        profile = await self.profile_repo.get_by_user_id(user_id)
        if not profile:
            raise EntityNotFoundException("PlayerProfile for user", user_id)

        # Convert preferences to dict if provided
        preferences_data = None
        if payload.sport_preferences is not None:
            # Validate sport IDs exist
            for pref in payload.sport_preferences:
                sport = await self.sport_repo.get_by_id(pref.sport_id)
                if not sport:
                    raise EntityNotFoundException("Sport", pref.sport_id)
            preferences_data = [p.model_dump() for p in payload.sport_preferences]

        updated = await self.profile_repo.update(
            profile=profile,
            bio=payload.bio,
            city=payload.city,
            avatar_url=payload.avatar_url,
            preferred_side=payload.preferred_side,
            preferences_data=preferences_data,
        )
        await self.session.commit()
        return updated


class SportService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.sport_repo = SportRepository(session)

    async def list_sports(self) -> List[Sport]:
        sports = await self.sport_repo.list_all()
        if not sports:
            await self.sport_repo.seed_default_sports()
            await self.session.commit()
            sports = await self.sport_repo.list_all()
        return sports
