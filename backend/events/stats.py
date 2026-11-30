from django.db.models import (
    Count,
    DecimalField,
    IntegerField,
    OuterRef,
    Q,
    QuerySet,
    Subquery,
    Sum,
    Value,
)
from django.db.models.expressions import CombinedExpression
from django.db.models.functions import Coalesce

from events.models import Event
from reservations.models import Guest, Payment, Reservation, counted_reservation_q

STATS_TOKEN_SALT = "show-stats"


def _count_per_event(queryset: QuerySet, event_field: str) -> Coalesce:
    """Count of `queryset` rows for the outer event (0 if none)."""
    return Coalesce(
        Subquery(
            queryset.filter(**{event_field: OuterRef("pk")})
            .order_by()
            .values(event_field)
            .annotate(count=Count("pk", distinct=True))
            .values("count"),
            output_field=IntegerField(),
        ),
        Value(0),
        output_field=IntegerField(),
    )


def _ticket_count(*reservation_q: Q, **reservation_filters) -> CombinedExpression:
    """Tickets of the event's reservations matching the filters: purchaser + each guest.

    Filters are lookups on Reservation (e.g. ``free_entrance=True``).
    """
    reservations = Reservation.objects.filter(*reservation_q, **reservation_filters)
    guests = Guest.objects.filter(reservation__in=reservations.values("pk"))
    return _count_per_event(reservations, "event") + _count_per_event(guests, "reservation__event")


def with_event_stats(queryset: QuerySet[Event]) -> QuerySet[Event]:
    """Annotate events with confirmed ticket counts, guest-list/reduced counts and revenue."""

    revenue_subquery = (
        Payment.objects.filter(
            reservation__event=OuterRef("pk"),
            status=Payment.Status.COMPLETED,
        )
        .values("reservation__event")
        .annotate(total=Sum("total"))
        .values("total")
    )

    paid = Payment.Status.COMPLETED

    # sold + reduced + guest list don't overlap and add up to annotated_reservation_count.
    return queryset.annotate(
        # Every ticket taking a seat: paid reservations + guest list.
        annotated_reservation_count=_ticket_count(counted_reservation_q()),
        total_revenue=Subquery(revenue_subquery, output_field=DecimalField()),
        sold_tickets=_ticket_count(payment__status=paid, reduced_ticket=False, free_entrance=False),
        reduced_tickets=_ticket_count(
            payment__status=paid, reduced_ticket=True, free_entrance=False
        ),
        # Guest-list entries are free, so they don't need a payment.
        guest_list_tickets=_ticket_count(free_entrance=True),
    )
