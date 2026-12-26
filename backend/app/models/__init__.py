"""
Central export for all 10 SQLAlchemy models.

Importing `app.models` ensures every table is registered on `Base.metadata`.
"""

from app.database import Base
from app.models.cart import Cart, CartItem
from app.models.conversation import Conversation, ConversationMessage
from app.models.order import Confirmation, Order, OrderItem
from app.models.otp import EmailOTP
from app.models.restaurant import Dish, Restaurant
from app.models.user import User

__all__ = [
    "Base",
    "User",
    "EmailOTP",
    "Restaurant",
    "Dish",
    "Cart",
    "CartItem",
    "Order",
    "OrderItem",
    "Confirmation",
    "Conversation",
    "ConversationMessage",
]
