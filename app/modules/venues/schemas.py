import uuid
from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field, field_validator


class VenueBase(BaseModel):
    name: str = Field(..., min_length=2, max_length=255, description="Sports ground / venue name")
    address: str = Field(..., min_length=3, max_length=512, description="Street address or locality")
    city: str = Field(..., min_length=2, max_length=128, description="City name")
    latitude: float = Field(..., description="Latitude coordinate between -90 and 90")
    longitude: float = Field(..., description="Longitude coordinate between -180 and 180")
    supported_sports: list[str] = Field(default_factory=lambda: ["Cricket", "Football"])
    amenities: list[str] = Field(default_factory=list)
    external_provider_id: str | None = None
    description: str | None = None

    @field_validator("latitude")
    @classmethod
    def validate_latitude(cls, v: float) -> float:
        if not (-90.0 <= v <= 90.0):
            raise ValueError("Latitude must be between -90 and 90 degrees")
        return v

    @field_validator("longitude")
    @classmethod
    def validate_longitude(cls, v: float) -> float:
        if not (-180.0 <= v <= 180.0):
            raise ValueError("Longitude must be between -180 and 180 degrees")
        return v


class VenueCreate(VenueBase):
    pass


class VenueUpdate(BaseModel):
    name: str | None = None
    address: str | None = None
    city: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    supported_sports: list[str] | None = None
    amenities: list[str] | None = None
    external_provider_id: str | None = None
    description: str | None = None
    is_verified: bool | None = None

    @field_validator("latitude")
    @classmethod
    def validate_latitude(cls, v: float | None) -> float | None:
        if v is not None and not (-90.0 <= v <= 90.0):
            raise ValueError("Latitude must be between -90 and 90 degrees")
        return v

    @field_validator("longitude")
    @classmethod
    def validate_longitude(cls, v: float | None) -> float | None:
        if v is not None and not (-180.0 <= v <= 180.0):
            raise ValueError("Longitude must be between -180 and 180 degrees")
        return v


class VenueRead(VenueBase):
    id: uuid.UUID
    is_verified: bool
    created_by_id: uuid.UUID | None = None
    distance_km: float | None = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
