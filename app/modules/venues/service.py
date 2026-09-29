import math
import uuid
from typing import Sequence
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import EntityNotFoundException
from app.modules.users.models import User
from app.modules.venues.models import Venue
from app.modules.venues.repository import VenueRepository
from app.modules.venues.schemas import VenueCreate, VenueRead, VenueUpdate


def haversine_distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """
    Calculate the great circle distance in kilometers between two points
    on the earth (specified in decimal degrees) using the Haversine formula.
    """
    earth_radius_km = 6371.0

    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)

    a = (
        math.sin(delta_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return round(earth_radius_km * c, 2)


class VenueService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.venue_repo = VenueRepository(session)

    async def get_venue(self, venue_id: uuid.UUID) -> Venue:
        venue = await self.venue_repo.get_by_id(venue_id)
        if not venue:
            raise EntityNotFoundException("Venue", str(venue_id))
        return venue

    async def create_venue(
        self,
        venue_data: VenueCreate,
        current_user: User | None = None,
        is_verified: bool = False,
    ) -> Venue:
        user_id = current_user.id if current_user else None
        return await self.venue_repo.create(
            venue_data=venue_data,
            created_by_id=user_id,
            is_verified=is_verified,
        )

    async def list_venues(
        self,
        city: str | None = None,
        sport: str | None = None,
        search: str | None = None,
        latitude: float | None = None,
        longitude: float | None = None,
        radius_km: float | None = None,
    ) -> list[VenueRead]:
        venues = await self.venue_repo.list_venues(city=city, sport=sport, search=search)
        
        venue_reads: list[VenueRead] = []

        if latitude is not None and longitude is not None:
            for venue in venues:
                dist = haversine_distance_km(latitude, longitude, venue.latitude, venue.longitude)
                if radius_km is not None and dist > radius_km:
                    continue
                v_read = VenueRead.model_validate(venue)
                v_read.distance_km = dist
                venue_reads.append(v_read)

            # Sort closest to farthest
            venue_reads.sort(key=lambda x: x.distance_km if x.distance_km is not None else float("inf"))
        else:
            for venue in venues:
                venue_reads.append(VenueRead.model_validate(venue))

        return venue_reads
