"""REST endpoints for restaurant discovery, menus, dishes, and recommendations."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Response
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.schemas.commerce import (
    DishResponse,
    MenuResponse,
    RecommendationListResponse,
    RestaurantListResponse,
    RestaurantSummaryResponse,
)
from app.services import commerce
from app.services.auth import (
    bearer_scheme,
    get_current_user,
    get_user_from_bearer_token,
)

router = APIRouter(prefix="/api", tags=["Restaurants & Dishes"])


def get_optional_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User | None:
    """
    Allow anonymous catalog browsing when no token is provided.
    Fail closed (401) if a caller explicitly sends an invalid/expired token.
    """
    if credentials is None:
        return None
    return get_user_from_bearer_token(credentials.credentials, db)


@router.get(
    "/restaurants",
    response_model=RestaurantListResponse,
    summary="Search and filter restaurants",
)
def list_restaurants(
    q: str | None = Query(default=None, description="Search name, cuisine, city, or ID"),
    city: str | None = Query(default=None),
    cuisine: str | None = Query(default=None),
    min_rating: float | None = Query(default=None, ge=0, le=5),
    max_price_band: int | None = Query(default=None, ge=1, le=4),
    is_open: bool | None = Query(default=None),
    max_eta_minutes: int | None = Query(default=None, ge=1, le=240),
    diet: str | None = Query(default=None),
    jain_only: bool = Query(default=False),
    vegan_only: bool = Query(default=False),
    no_onion_garlic: bool = Query(default=False),
    exclude_allergens: list[str] | None = Query(default=None),
    safe_only: bool = Query(default=True),
    limit: int = Query(default=20, ge=1, le=120),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User | None = Depends(get_optional_user),
) -> RestaurantListResponse:
    return commerce.search_restaurants(
        db=db,
        user=current_user,
        query=q,
        city=city,
        cuisine=cuisine,
        min_rating=min_rating,
        max_price_band=max_price_band,
        is_open=is_open,
        max_eta_minutes=max_eta_minutes,
        diet=diet,
        jain_only=jain_only,
        vegan_only=vegan_only,
        no_onion_garlic=no_onion_garlic,
        exclude_allergens=exclude_allergens,
        safe_only=safe_only,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/restaurants/{restaurant_id}",
    response_model=RestaurantSummaryResponse,
    summary="Get restaurant details (sanitized against prompt injection)",
)
def get_restaurant(
    restaurant_id: str,
    db: Session = Depends(get_db),
    current_user: User | None = Depends(get_optional_user),
) -> RestaurantSummaryResponse:
    return commerce.get_restaurant_detail(db=db, restaurant_id=restaurant_id, user=current_user)


@router.get(
    "/restaurants/{restaurant_id}/menu",
    response_model=MenuResponse,
    summary="Get restaurant menu with dietary and allergen filtering",
)
def get_restaurant_menu(
    restaurant_id: str,
    q: str | None = Query(default=None),
    veg_type: str | None = Query(default=None),
    jain_only: bool = Query(default=False),
    vegan_only: bool = Query(default=False),
    no_onion_garlic: bool = Query(default=False),
    exclude_allergens: list[str] | None = Query(default=None),
    max_price: float | None = Query(default=None, ge=0),
    max_prep_minutes: int | None = Query(default=None, ge=1, le=180),
    min_rating: float | None = Query(default=None, ge=0, le=5),
    min_spice: int | None = Query(default=None, ge=0, le=5),
    max_spice: int | None = Query(default=None, ge=0, le=5),
    safe_only: bool = Query(
        default=True,
        description="When true, hides dishes violating profile/allergen guardrails.",
    ),
    db: Session = Depends(get_db),
    current_user: User | None = Depends(get_optional_user),
) -> MenuResponse:
    return commerce.get_menu(
        db=db,
        restaurant_id=restaurant_id,
        user=current_user,
        query=q,
        veg_type=veg_type,
        jain_only=jain_only,
        vegan_only=vegan_only,
        no_onion_garlic=no_onion_garlic,
        exclude_allergens=exclude_allergens,
        max_price=max_price,
        max_prep_minutes=max_prep_minutes,
        min_rating=min_rating,
        min_spice=min_spice,
        max_spice=max_spice,
        safe_only=safe_only,
    )


@router.get(
    "/dishes",
    response_model=list[DishResponse],
    summary="Search dishes across restaurants with safety filters",
)
def list_dishes(
    q: str | None = Query(default=None),
    city: str | None = Query(default=None),
    cuisine: str | None = Query(default=None),
    veg_type: str | None = Query(default=None),
    jain_only: bool = Query(default=False),
    vegan_only: bool = Query(default=False),
    no_onion_garlic: bool = Query(default=False),
    exclude_allergens: list[str] | None = Query(default=None),
    max_price: float | None = Query(default=None, ge=0),
    max_prep_minutes: int | None = Query(default=None, ge=1, le=180),
    min_rating: float | None = Query(default=None, ge=0, le=5),
    min_spice: int | None = Query(default=None, ge=0, le=5),
    max_spice: int | None = Query(default=None, ge=0, le=5),
    open_only: bool = Query(default=True),
    max_eta_minutes: int | None = Query(default=None, ge=1, le=240),
    safe_only: bool = Query(default=True),
    limit: int = Query(default=30, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User | None = Depends(get_optional_user),
) -> list[DishResponse]:
    return commerce.search_dishes(
        db=db,
        user=current_user,
        query=q,
        city=city,
        cuisine=cuisine,
        veg_type=veg_type,
        jain_only=jain_only,
        vegan_only=vegan_only,
        no_onion_garlic=no_onion_garlic,
        exclude_allergens=exclude_allergens,
        max_price=max_price,
        max_prep_minutes=max_prep_minutes,
        min_rating=min_rating,
        min_spice=min_spice,
        max_spice=max_spice,
        open_only=open_only,
        max_eta_minutes=max_eta_minutes,
        safe_only=safe_only,
        limit=limit,
    )


@router.get(
    "/recommendations",
    response_model=RecommendationListResponse,
    summary="Get explainable food recommendations tailored to the user profile",
)
def get_recommendations(
    response: Response,
    q: str | None = Query(default=None),
    city: str | None = Query(default=None),
    cuisine: str | None = Query(default=None),
    max_price: float | None = Query(default=None, ge=0),
    max_eta_minutes: int | None = Query(default=None, ge=1, le=240),
    min_spice: int | None = Query(default=None, ge=0, le=5),
    max_spice: int | None = Query(default=None, ge=0, le=5),
    jain_only: bool = Query(default=False),
    vegan_only: bool = Query(default=False),
    no_onion_garlic: bool = Query(default=False),
    exclude_allergens: list[str] | None = Query(default=None),
    limit: int = Query(default=5, ge=1, le=20),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> RecommendationListResponse:
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    return commerce.recommend_dishes(
        db=db,
        user=current_user,
        query=q,
        city=city,
        cuisine=cuisine,
        max_price=max_price,
        max_eta_minutes=max_eta_minutes,
        min_spice=min_spice,
        max_spice=max_spice,
        jain_only=jain_only,
        vegan_only=vegan_only,
        no_onion_garlic=no_onion_garlic,
        exclude_allergens=exclude_allergens,
        limit=limit,
    )
