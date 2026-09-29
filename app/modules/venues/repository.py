import uuid
from typing import Sequence
from sqlalchemy import select, or_, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.venues.models import Venue
from app.modules.venues.schemas import VenueCreate, VenueUpdate


class VenueRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_by_id(self, venue_id: uuid.UUID) -> Venue | None:
        query = select(Venue).where(Venue.id == venue_id)
        result = await self.session.execute(query)
        return result.scalar_one_or_none()

    async def create(
        self,
        venue_data: VenueCreate,
        created_by_id: uuid.UUID | None = None,
        is_verified: bool = False,
    ) -> Venue:
        venue = Venue(
            name=venue_data.name,
            address=venue_data.address,
            city=venue_data.city,
            latitude=venue_data.latitude,
            longitude=venue_data.longitude,
            supported_sports=venue_data.supported_sports,
            amenities=venue_data.amenities,
            external_provider_id=venue_data.external_provider_id,
            description=venue_data.description,
            is_verified=is_verified,
            created_by_id=created_by_id,
        )
        self.session.add(venue)
        await self.session.flush()
        return venue

    async def update(self, venue: Venue, update_data: VenueUpdate) -> Venue:
        data = update_data.model_dump(exclude_unset=True)
        for key, value in data.items():
            setattr(venue, key, value)
        await self.session.flush()
        return venue

    async def list_venues(
        self,
        city: str | None = None,
        sport: str | None = None,
        search: str | None = None,
    ) -> Sequence[Venue]:
        query = select(Venue)
        conditions = []

        if city:
            conditions.append(func.lower(Venue.city) == city.strip().lower())

        if search:
            search_term = f"%{search.strip().lower()}%"
            conditions.append(
                or_(
                    func.lower(Venue.name).like(search_term),
                    func.lower(Venue.address).like(search_term),
                    func.lower(Venue.city).like(search_term),
                )
            )

        if conditions:
            query = query.where(*conditions)

        query = query.order_by(Venue.name.asc())
        result = await self.session.execute(query)
        venues = result.scalars().all()

        # If sport filter is specified, filter in Python to handle JSON list compatibility across SQLite & Postgres
        if sport:
            sport_norm = sport.strip().lower()
            venues = [
                v for v in venues
                if any(sport_norm == s.lower() for s in (v.supported_sports or []))
            ]

        return venues

    async def seed_default_venues(self) -> None:
        """Seed realistic community sports grounds if none exist."""
        result = await self.session.execute(select(func.count(Venue.id)))
        count = result.scalar_one()
        if count > 0:
            return

        default_venues = [
            # Bengaluru grounds
            Venue(
                name="Kanteerava Outdoor Stadium",
                address="Kasturba Road, Sampangi Rama Nagara",
                city="Bengaluru",
                latitude=12.9698,
                longitude=77.5926,
                supported_sports=["Football", "Cricket"],
                amenities=["Floodlights", "Parking", "Washrooms", "Drinking Water"],
                is_verified=True,
                description="Iconic multi-purpose athletic and sports stadium in central Bengaluru.",
            ),
            Venue(
                name="HAL Sports Club Ground",
                address="HAL Old Airport Rd, Vimanapura",
                city="Bengaluru",
                latitude=12.9572,
                longitude=77.6710,
                supported_sports=["Cricket", "Football"],
                amenities=["Turf Ground", "Parking", "Changing Rooms"],
                is_verified=True,
                description="Large green sports field with dedicated cricket pitch and football turf.",
            ),
            Venue(
                name="Adugodi Football Ground",
                address="Hosur Rd, Adugodi",
                city="Bengaluru",
                latitude=12.9372,
                longitude=77.6111,
                supported_sports=["Football"],
                amenities=["Floodlights", "Artificial Turf", "Washrooms"],
                is_verified=True,
                description="Community football ground popular for 7-a-side and 11-a-side friendly matches.",
            ),
            Venue(
                name="HSR Layout Sector 2 Play Ground",
                address="24th Main Rd, Sector 2, HSR Layout",
                city="Bengaluru",
                latitude=12.9116,
                longitude=77.6534,
                supported_sports=["Cricket", "Football"],
                amenities=["Open Ground", "Drinking Water", "Street Parking"],
                is_verified=True,
                description="Vibrant neighbourhood ground frequently hosting weekend community matches.",
            ),
            Venue(
                name="Koramangala Cricket Ground",
                address="8th Block, Koramangala",
                city="Bengaluru",
                latitude=12.9352,
                longitude=77.6245,
                supported_sports=["Cricket"],
                amenities=["Cricket Nets", "Pavilion", "Parking"],
                is_verified=True,
                description="Well-maintained open pitch dedicated to weekend community cricket matches.",
            ),
            Venue(
                name="Indiranagar Club Grounds",
                address="9th Main Rd, HAL 2nd Stage, Indiranagar",
                city="Bengaluru",
                latitude=12.9724,
                longitude=77.6412,
                supported_sports=["Cricket", "Football"],
                amenities=["Floodlights", "Changing Rooms", "Cafeteria", "Parking"],
                is_verified=True,
                description="Premium sports club ground with night lighting and locker amenities.",
            ),
            # Mumbai grounds
            Venue(
                name="Oval Maidan Sports Ground",
                address="Maharshi Karve Rd, Churchgate",
                city="Mumbai",
                latitude=18.9298,
                longitude=72.8290,
                supported_sports=["Cricket", "Football"],
                amenities=["Open Ground", "Multiple Pitches", "Drinking Water"],
                is_verified=True,
                description="Historic public ground in South Mumbai, birth of many cricket rivalries.",
            ),
            Venue(
                name="Shivaji Park Ground",
                address="Dadar West",
                city="Mumbai",
                latitude=19.0270,
                longitude=72.8385,
                supported_sports=["Cricket", "Football"],
                amenities=["Cricket Nets", "Pavilion", "Seating"],
                is_verified=True,
                description="The cradle of Indian cricket, bustling with amateur and club matches every day.",
            ),
            Venue(
                name="Cooperage Football Stadium Ground",
                address="Maharshi Karve Rd, Nariman Point",
                city="Mumbai",
                latitude=18.9234,
                longitude=72.8271,
                supported_sports=["Football"],
                amenities=["FIFA Certified Turf", "Floodlights", "Seating", "Washrooms"],
                is_verified=True,
                description="Modern synthetic turf ground equipped with state-of-the-art night lights.",
            ),
            # Delhi grounds
            Venue(
                name="Thyagaraj Sports Complex Ground",
                address="INA Colony",
                city="Delhi",
                latitude=28.5772,
                longitude=77.2144,
                supported_sports=["Football", "Cricket"],
                amenities=["Floodlights", "Locker Rooms", "Parking"],
                is_verified=True,
                description="State-of-the-art outdoor ground with green turf and spectator seating.",
            ),
            Venue(
                name="Jawaharlal Nehru Stadium Outer Grounds",
                address="Pragati Vihar",
                city="Delhi",
                latitude=28.5828,
                longitude=77.2344,
                supported_sports=["Football", "Cricket"],
                amenities=["Running Track", "Floodlights", "Washrooms", "Parking"],
                is_verified=True,
                description="Expansive outdoor multi-sport training grounds.",
            ),
        ]
        self.session.add_all(default_venues)
        await self.session.flush()
