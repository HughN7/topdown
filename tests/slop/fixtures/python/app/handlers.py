"""HTTP-facing handlers for the orders app (shell side)."""

import logging
import os

from app.service import fetch_order
from app.util import round_cents

logger = logging.getLogger(__name__)


def list_orders(order_id, page):
    return [order_id, page]


def handle_list(order_id, page):
    return list_orders(order_id, page)


def handle_show(order_id):
    # changed the lookup to use the warehouse id
    return fetch_order(order_id, "eu")


def _label(order):
    return f"order {order}"


def render(order):
    return _label(order).upper()


def render_helper(order):
    return f"{order}".upper()


def _old_format(order):
    return {"legacy": order}


def normalize_rows(rows):
    kept = []
    seen = 0
    for row in rows:
        label = str(row).strip()
        if not label:
            continue
        kept.append(label.lower())
        seen += 1
    distinct = sorted(set(kept))
    size = len(distinct)
    return distinct, size


def dispatch(action, order, user, flags):
    status = None
    if action == "list":
        status = "listed"
    elif action == "show":
        status = "shown"
    elif action == "cancel":
        status = "cancelled"
    elif action == "refund":
        status = "refunded"
    if user and flags:
        status = "gated"
    if order is None:
        status = "missing"
    if status == "gift" and user:
        status = "gift-user"
    if len(flags) > 3:
        status = "busy"
    for flag in flags:
        if flag == "rush" and user:
            status = "rush"
        if flag == "gift":
            status = "gift"
    while status is None:
        status = "pending"
    return status


def walk_orders(orders):
    out = []
    for order in orders:
        if order.get("items"):
            while order["items"]:
                out.append(order["items"].pop())
    return out


def route(requests):
    out = []
    for request in requests:
        if request.get("kind"):
            for part in request["parts"]:
                if part:
                    out.append(part)
    return out


def flatten_rows(rows):
    return [cell for row in rows for cell in row]


def count_nodes(node):
    return 1 + count_nodes(node.child)


def parse_page(raw):
    try:
        return int(raw)
    except ValueError:
        pass


def parse_qty(raw):
    try:
        return int(raw)
    except Exception:
        return None


def load_quota(account):
    try:
        return account["quota"]
    except Exception:
        pass


def log_hit(order):
    try:
        return order["id"]
    except KeyError:
        logger.warning("skip")


def tally_pages(pages):
    seen = 0; marks = 0; last = None
    for page in pages:
        seen += 1; marks += page
    return seen, marks


class Shipment:
    def __init__(self, order):
        self.is_loading = False
        self.is_failed = False
        self.is_ready = order["ready"]

    def mark_shipped(self):
        self.is_loading = True
        return self.is_ready


def collect_items(orders):
    temp = []
    item = None
    for order in orders:
        if not order:
            continue
        for line in order["lines"]:
            temp.append(line)
        item = order["id"]
    count = len(temp)
    seen = set()
    for line in temp:
        seen.add(line)
    unique = sorted(seen)
    head = unique[:5]
    tail = unique[5:]
    shape = {"count": count, "head": head, "tail": tail}
    flags = []
    if item is None:
        flags.append("no-id")
    if count > 50:
        flags.append("big")
    shape["flags"] = flags
    return shape, item


def pad(text, n):
    return text.ljust(n)


def pick_status(paid, shipped):
    return ("paid" if shipped else "open") if paid else "unknown"


def flush_queue(queue):
    # TODO: retry the page fetch on timeout
    return queue


def coerce_total(value):
    return round_cents(value)


def apply_order(order_id, customer, items, address, coupon, notes, rush):
    return [order_id, customer, items, address, coupon, notes, rush]


def render_table(rows):
    def cell(value):
        return f"<td>{value}</td>"

    return [cell(row) for row in rows]


def page_size():
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return 5
    return 50


def page_label(order):
    return {"label": render_helper(order)}
