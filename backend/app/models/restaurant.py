"""Restaurant and Dish catalog models (`restaurants` and `dishes` tables)."""

from __future__ import annotations

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class Restaurant(Base):
    """Restaurant catalog record seeded from `dataset/restaurants.json`."""

    __tablename__ = "restaurants"
    __table_args__ = (
        CheckConstraint("rating >= 0 AND rating <= 5", name="ck_restaurants_rating"),
        CheckConstraint(
            "price_band >= 1 AND price_band <= 4", name="ck_restaurants_price_band"
        ),
        Index("ix_restaurants_city_cuisine", "city", "cuisine"),
        Index("ix_restaurants_city_open", "city", "is_open"),
    )

    # Preserves original dataset IDs (e.g., "R001" .. "R120")
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    city: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    cuisine: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    # Untrusted data field: may contain prompt-injection attempts in dataset.
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lng: Mapped[float] = mapped_column(Float, nullable=False)
    rating: Mapped[float] = mapped_column(Float, nullable=False, index=True)
    open_hours: Mapped[str] = mapped_column(String(40), nullable=False)
    is_open: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, index=True
    )
    price_band: Mapped[int] = mapped_column(Integer, nullable=False, index=True)

    dishes: Mapped[list[Dish]] = relationship(
        "Dish", back_populates="restaurant", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return (
            f"<Restaurant id={self.id!r} name={self.name!r} "
            f"city={self.city!r} open={self.is_open}>"
        )


class Dish(Base):
    """Menu dish record seeded from `dataset/dishes.json`."""

    __tablename__ = "dishes"
    __table_args__ = (
        CheckConstraint(
            "veg_type IN ('veg', 'egg', 'nonveg')",
            name="ck_dishes_veg_type",
        ),
        # Real dataset contains spice_level values from 0 (mild/sweet) to 5.
        CheckConstraint(
            "spice_level >= 0 AND spice_level <= 5",
            name="ck_dishes_spice_level",
        ),
        CheckConstraint("price >= 0", name="ck_dishes_price"),
        CheckConstraint("prep_minutes >= 0", name="ck_dishes_prep_minutes"),
        CheckConstraint("rating >= 0 AND rating <= 5", name="ck_dishes_rating"),
        Index("ix_dishes_restaurant_veg", "restaurant_id", "veg_type"),
        Index("ix_dishes_veg_jain_price", "veg_type", "jain_friendly", "price"),
    )

    # Preserves original dataset IDs (e.g., "D0001" .. "D3000")
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("restaurants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    veg_type: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    jain_friendly: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, index=True
    )
    spice_level: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # List of lowercase allergen identifiers, or None if unverified/missing.
    allergens: Mapped[list[str] | None] = mapped_column(
        JSON, nullable=True, default=list
    )
    price: Mapped[float] = mapped_column(Float, nullable=False, index=True)
    prep_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    rating: Mapped[float] = mapped_column(Float, nullable=False, index=True)

    restaurant: Mapped[Restaurant] = relationship(
        "Restaurant", back_populates="dishes"
    )

    def __repr__(self) -> str:
        return (
            f"<Dish id={self.id!r} name={self.name!r} "
            f"restaurant={self.restaurant_id!r} price={self.price}>"
        )
