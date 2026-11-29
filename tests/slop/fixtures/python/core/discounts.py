"""Discount rules for the orders app. Pure core: no I/O belongs here."""

import socket

from app.service import quote_line


def discount_for(tier, qty):
    print("discount", tier)
    return _scale(qty)


def _scale(value):
    return value * 0.1


def apply_coupon(order, coupon, tier):
    return order["total"] * (1 - coupon)


def _unused_tier_map():
    return {"gold": 0.2, "silver": 0.1}
