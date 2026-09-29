import uuid
from typing import List, Optional
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.modules.venues.schemas import VenueCreate, VenueRead
from app.modules.venues.service import VenueService
from app.modules.users.models import User

router = APIRouter(tags=["Sports Grounds & Venues"])


@router.get(
    "/venues",
    response_model=List[VenueRead],
    status_code=status.HTTP_200_OK,
    summary="Discover sports grounds with optional city, sport, search, and map distance filter",
)
async def list_venues(
    city: Optional[str] = Query(None, description="Filter by city name"),
    sport: Optional[str] = Query(None, description="Filter by supported sport e.g. Cricket, Football"),
    search: Optional[str] = Query(None, description="Search venue by name, locality or city"),
    latitude: Optional[float] = Query(None, ge=-90.0, le=90.0, description="User current latitude for nearby search"),
    longitude: Optional[float] = Query(None, ge=-180.0, le=180.0, description="User current longitude for nearby search"),
    radius_km: Optional[float] = Query(25.0, ge=0.5, le=500.0, description="Discovery radius in kilometers"),
    db: AsyncSession = Depends(get_db),
):
    service = VenueService(db)
    return await service.list_venues(
        city=city,
        sport=sport,
        search=search,
        latitude=latitude,
        longitude=longitude,
        radius_km=radius_km,
    )


@router.post(
    "/venues",
    response_model=VenueRead,
    status_code=status.HTTP_201_CREATED,
    summary="Add a new or custom community sports ground",
)
async def create_venue(
    venue_in: VenueCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = VenueService(db)
    venue = await service.create_venue(venue_data=venue_in, current_user=current_user)
    await db.commit()
    await db.refresh(venue)
    return venue


@router.get(
    "/venues/{venue_id}",
    response_model=VenueRead,
    status_code=status.HTTP_200_OK,
    summary="Get venue details and amenities by ID",
)
async def get_venue(
    venue_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    service = VenueService(db)
    return await service.get_venue(venue_id)
