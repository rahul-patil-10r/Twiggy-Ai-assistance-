"""Deterministic order lifecycle simulator.

Advances orders through:
    PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED
(and preserves CANCELLED / DELIVERED terminal states).

Step duration is controlled by `settings.order_status_step_seconds`
(ORDER_STATUS_STEP_SECONDS env var), so demos feel live while tests stay fast.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.database.models import Order, OrderStatusEnum

STATUS_SEQUENCE: tuple[str, ...] = (
    OrderStatusEnum.PLACED.value,
    OrderStatusEnum.ACCEPTED.value,
    OrderStatusEnum.PREPARING.value,
    OrderStatusEnum.OUT_FOR_DELIVERY.value,
    OrderStatusEnum.DELIVERED.value,
)

CANCELLABLE_STATUSES: frozenset[str] = frozenset(
    {OrderStatusEnum.PLACED.value, OrderStatusEnum.ACCEPTED.value}
)

TERMINAL_STATUSES: frozenset[str] = frozenset(
    {OrderStatusEnum.DELIVERED.value, OrderStatusEnum.CANCELLED.value}
)


def ensure_utc(dt: datetime) -> datetime:
    """Normalize SQLite naive datetimes and tz-aware datetimes to UTC."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def compute_simulated_status(
    created_at: datetime,
    current_status: str,
    *,
    now: datetime | None = None,
    step_seconds: int | None = None,
) -> str:
    """Return the lifecycle status implied by elapsed time since order creation."""
    if current_status in TERMINAL_STATUSES:
        return current_status

    step = settings.order_status_step_seconds if step_seconds is None else step_seconds
    if step <= 0:
        return current_status

    ref = ensure_utc(now) if now is not None else datetime.now(timezone.utc)
    created = ensure_utc(created_at)
    elapsed = max(0.0, (ref - created).total_seconds())
    target_idx = min(int(elapsed // step), len(STATUS_SEQUENCE) - 1)

    try:
        current_idx = STATUS_SEQUENCE.index(current_status)
    except ValueError:
        return current_status

    return STATUS_SEQUENCE[max(current_idx, target_idx)]


def advance_order_status(
    order: Order,
    db: Session,
    *,
    now: datetime | None = None,
    step_seconds: int | None = None,
) -> Order:
    """Advance an order's persisted status based on elapsed time if applicable."""
    new_status = compute_simulated_status(
        order.created_at, order.status, now=now, step_seconds=step_seconds
    )
    if new_status != order.status:
        order.status = new_status
        order.status_updated_at = ensure_utc(now) if now is not None else datetime.now(timezone.utc)
        db.add(order)
        db.commit()
        db.refresh(order)
    return order


def build_order_timeline(
    order: Order,
    *,
    step_seconds: int | None = None,
) -> list[dict]:
    """Return the lifecycle timeline with reached flags and estimated timestamps."""
    step = settings.order_status_step_seconds if step_seconds is None else step_seconds
    created = ensure_utc(order.created_at)
    is_cancelled = order.status == OrderStatusEnum.CANCELLED.value
    current_idx = -1 if is_cancelled else STATUS_SEQUENCE.index(order.status)

    timeline: list[dict] = []
    for idx, status_name in enumerate(STATUS_SEQUENCE):
        est_ts = created + timedelta(seconds=max(0, step) * idx) if step > 0 else created
        timeline.append(
            {
                "status": status_name,
                "reached": (not is_cancelled) and (idx <= current_idx),
                "timestamp": est_ts,
            }
        )
    if is_cancelled:
        timeline.append(
            {
                "status": OrderStatusEnum.CANCELLED.value,
                "reached": True,
                "timestamp": ensure_utc(order.cancelled_at or order.status_updated_at),
            }
        )
    return timeline
