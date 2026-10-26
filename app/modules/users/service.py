import uuid
from typing import List, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.exceptions import AppException, EntityNotFoundException
from app.modules.users.models import User, PlayerProfile, Sport
from app.modules.users.repository import UserRepository, ProfileRepository, SportRepository
from app.modules.users.schemas import PlayerProfileUpdate, UserUpdate
from app.modules.users.strengths import invalid_tags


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
            # Validate sport IDs exist and strengths belong to that sport
            for pref in payload.sport_preferences:
                sport = await self.sport_repo.get_by_id(pref.sport_id)
                if not sport:
                    raise EntityNotFoundException("Sport", pref.sport_id)
                bad = invalid_tags(sport.slug, pref.strength_tags)
                if bad:
                    raise AppException(400, "INVALID_STRENGTH_TAGS", f"Unknown {sport.name} strengths: {bad}")
            preferences_data = [p.model_dump() for p in payload.sport_preferences]

        await self._apply_findable_settings(user_id, profile, payload)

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

    async def _apply_findable_settings(
        self, user_id: uuid.UUID, profile: PlayerProfile, payload: PlayerProfileUpdate
    ) -> None:
        if payload.is_discoverable:
            user = await self.session.get(User, user_id)
            if user and user.is_guest:
                raise AppException(
                    400, "GUEST_NOT_DISCOVERABLE", "Save your account with an email and password before organizers can find you."
                )
        for field in ("is_discoverable", "accepts_match_requests", "availability"):
            value = getattr(payload, field)
            if value is not None:
                setattr(profile, field, value)
        if payload.area_label is not None:
            profile.area_label = payload.area_label.strip() or None
        if payload.clear_home_location:
            profile.home_lat = profile.home_lng = None
        elif payload.home_lat is not None and payload.home_lng is not None:
            # ~1 km precision: enough for "2-5 km away", too coarse to find someone's house
            profile.home_lat = round(payload.home_lat, 2)
            profile.home_lng = round(payload.home_lng, 2)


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
