import shutil
import tempfile
from datetime import timedelta
from decimal import Decimal
from io import BytesIO
from typing import Any

from django.conf import settings
from django.core import signing
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone
from PIL import Image

from config.image_processor import process_image
from events.models import Event
from events.stats import STATS_TOKEN_SALT
from reservations.models import Guest, Payment, Reservation
from shows.models import PastShow, Show, UnscheduledShow, UpcomingShow

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def make_image() -> SimpleUploadedFile:
    buf = BytesIO()
    Image.new("RGB", (10, 10), color="red").save(buf, format="JPEG")
    buf.seek(0)
    return SimpleUploadedFile("test.jpg", buf.read(), content_type="image/jpeg")


def make_banner_image() -> SimpleUploadedFile:
    buf = BytesIO()
    Image.new("RGB", (400, 225), color="blue").save(buf, format="JPEG")
    buf.seek(0)
    return SimpleUploadedFile("banner.jpg", buf.read(), content_type="image/jpeg")


def make_show(**kwargs: Any) -> Show:
    defaults = dict(
        title="Test Show",
        description="A description",
        cast="A cast",
        card_image=make_image(),
        banner_image=make_banner_image(),
        private=False,
    )
    defaults.update(kwargs)
    return Show.objects.create(**defaults)


def make_event(show: Show, offset_days: int = 7) -> Event:
    base = timezone.now() + timedelta(days=offset_days)
    return Event.objects.create(
        show=show,
        admission=base.replace(hour=19, minute=0, second=0, microsecond=0),
        begin=base.replace(hour=20, minute=0, second=0, microsecond=0),
        reservation_capacity=150,
        open_for_reservation=True,
    )


def make_reservation(event: Event, **kwargs: Any) -> Reservation:
    defaults = dict(first_name="Test", last_name="User", email="test@example.com")
    defaults.update(kwargs)
    return Reservation.objects.create(event=event, **defaults)


def make_payment(
    reservation: Reservation,
    *,
    total: Decimal | int = 15,
    status: str = Payment.Status.COMPLETED,
) -> Payment:
    payment = Payment.objects.create(
        reservation=reservation,
        total=Decimal(total),
        custom_ticket_price=15,
        status=Payment.Status.PENDING,
    )
    if status != Payment.Status.PENDING:
        Payment.objects.filter(pk=payment.pk).update(status=status)
        payment.status = status
    return payment


def make_stats_token(show: Show) -> str:
    return signing.dumps({"show_id": show.pk}, salt=STATS_TOKEN_SALT)


# ---------------------------------------------------------------------------
# Show model
# ---------------------------------------------------------------------------


class ShowModelTest(TestCase):
    def setUp(self) -> None:
        self.show = make_show()

    def test_str_is_title(self) -> None:
        self.assertEqual(str(self.show), "Test Show")

    def test_future_events_returns_upcoming(self) -> None:
        event = make_event(self.show, offset_days=5)
        self.assertIn(event, self.show.future_events())

    def test_future_events_excludes_past(self) -> None:
        past = make_event(self.show, offset_days=-1)
        self.assertNotIn(past, self.show.future_events())

    def test_last_event_returns_latest(self) -> None:
        make_event(self.show, offset_days=3)
        later = make_event(self.show, offset_days=10)
        self.assertEqual(self.show.last_event(), later)

    def test_first_event_returns_earliest(self) -> None:
        earlier = make_event(self.show, offset_days=3)
        make_event(self.show, offset_days=10)
        self.assertEqual(self.show.first_event(), earlier)

    def test_reservation_open_true_when_event_open(self) -> None:
        make_event(self.show)
        self.assertTrue(self.show.reservation_open())

    def test_reservation_open_false_with_no_events(self) -> None:
        self.assertFalse(self.show.reservation_open())

    def test_reservation_open_false_when_all_closed(self) -> None:
        make_event(self.show, offset_days=-1)
        self.assertFalse(self.show.reservation_open())

    def test_reservation_closed_false_with_no_events(self) -> None:
        self.assertFalse(self.show.reservation_closed())

    def test_reservation_closed_false_with_future_event(self) -> None:
        make_event(self.show, offset_days=-1)
        make_event(self.show, offset_days=5)
        self.assertFalse(self.show.reservation_closed())

    def test_reservation_closed_true_when_all_events_started(self) -> None:
        make_event(self.show, offset_days=-1)
        self.assertTrue(self.show.reservation_closed())

    def test_show_in_preview_true_for_public_with_future_event(self) -> None:
        make_event(self.show)
        self.assertTrue(self.show.show_in_preview())

    def test_show_in_preview_false_for_private_show(self) -> None:
        self.show.private = True
        self.show.save()
        make_event(self.show)
        self.assertFalse(self.show.show_in_preview())

    def test_show_in_preview_true_for_public_with_no_events(self) -> None:
        self.assertTrue(self.show.show_in_preview())

    def test_show_in_preview_false_when_last_event_long_past(self) -> None:
        make_event(self.show, offset_days=-2)
        self.assertFalse(self.show.show_in_preview())

    def test_events_in_preview_includes_future_event(self) -> None:
        event = make_event(self.show, offset_days=5)
        self.assertIn(event, self.show.events_in_preview())

    def test_events_in_preview_includes_event_within_grace_period(self) -> None:
        recent = Event.objects.create(
            show=self.show,
            admission=timezone.now() - timedelta(hours=2),
            begin=timezone.now() - timedelta(hours=1),
            reservation_capacity=150,
            open_for_reservation=True,
        )
        self.assertIn(recent, self.show.events_in_preview())

    def test_events_in_preview_excludes_event_past_grace_period(self) -> None:
        old = Event.objects.create(
            show=self.show,
            admission=timezone.now() - timedelta(hours=6),
            begin=timezone.now() - timedelta(hours=5),
            reservation_capacity=150,
            open_for_reservation=True,
        )
        self.assertNotIn(old, self.show.events_in_preview())

    def test_dates_text_joins_future_events(self) -> None:
        make_event(self.show, offset_days=3)
        make_event(self.show, offset_days=10)
        result = self.show.dates_text()
        self.assertIn("/", result)

    def test_dates_text_empty_when_no_future_events(self) -> None:
        self.assertEqual(self.show.dates_text(), "")

    def test_lastmod_format(self) -> None:
        self.assertRegex(self.show.lastmod(), r"\d{4}-\d{2}-\d{2}")

    def test_sales_token_generated_on_creation(self) -> None:
        self.assertTrue(self.show.sales_token)

    def test_sales_url_contains_show_and_token(self) -> None:
        self.assertEqual(
            self.show.sales_url,
            f"{settings.FRONTEND_URL}/shows/{self.show.pk}/stats?token={self.show.sales_token}",
        )

    def test_sales_token_is_stable_across_saves(self) -> None:
        token = self.show.sales_token
        self.show.title = "Renamed"
        self.show.save()
        self.show.refresh_from_db()
        self.assertEqual(self.show.sales_token, token)

    def test_sold_out_false_with_no_events(self) -> None:
        # Nothing to reserve yet is not the same as sold out
        self.assertFalse(self.show.sold_out())

    def test_sold_out_false_when_events_not_sold_out(self) -> None:
        make_event(self.show)
        self.assertFalse(self.show.sold_out())

    def test_sold_out_true_when_all_future_events_sold_out(self) -> None:
        from reservations.models import Payment, Reservation

        # Create two future events, both at capacity
        event1 = Event.objects.create(
            show=self.show,
            admission=timezone.now() + timedelta(days=5),
            begin=timezone.now() + timedelta(days=5, hours=1),
            reservation_capacity=1,
            open_for_reservation=True,
        )
        event2 = Event.objects.create(
            show=self.show,
            admission=timezone.now() + timedelta(days=10),
            begin=timezone.now() + timedelta(days=10, hours=1),
            reservation_capacity=1,
            open_for_reservation=True,
        )

        # Fill both events over capacity
        for event in [event1, event2]:
            res1 = Reservation.objects.create(
                event=event, first_name="A", last_name="B", email=f"a{event.id}@example.com"
            )
            Payment.objects.create(
                reservation=res1, total=15, custom_ticket_price=15, status=Payment.Status.COMPLETED
            )
            res2 = Reservation.objects.create(
                event=event, first_name="C", last_name="D", email=f"c{event.id}@example.com"
            )
            Payment.objects.create(
                reservation=res2, total=15, custom_ticket_price=15, status=Payment.Status.COMPLETED
            )

        self.assertTrue(self.show.sold_out())

    def test_sold_out_false_when_some_events_not_sold_out(self) -> None:
        from reservations.models import Payment, Reservation

        # Create two events: one sold out, one not
        sold_out_event = Event.objects.create(
            show=self.show,
            admission=timezone.now() + timedelta(days=5),
            begin=timezone.now() + timedelta(days=5, hours=1),
            reservation_capacity=1,
            open_for_reservation=True,
        )
        Event.objects.create(
            show=self.show,
            admission=timezone.now() + timedelta(days=10),
            begin=timezone.now() + timedelta(days=10, hours=1),
            reservation_capacity=10,
            open_for_reservation=True,
        )

        # Fill the first event over capacity
        res1 = Reservation.objects.create(
            event=sold_out_event, first_name="A", last_name="B", email="a@example.com"
        )
        Payment.objects.create(
            reservation=res1, total=15, custom_ticket_price=15, status=Payment.Status.COMPLETED
        )
        res2 = Reservation.objects.create(
            event=sold_out_event, first_name="C", last_name="D", email="c@example.com"
        )
        Payment.objects.create(
            reservation=res2, total=15, custom_ticket_price=15, status=Payment.Status.COMPLETED
        )

        # Show should not be sold out if one event has availability
        self.assertFalse(self.show.sold_out())

    def test_sold_out_true_for_event_sold_out_within_grace_period(self) -> None:
        from reservations.models import Payment, Reservation

        # Event already began 1h ago (still within the 4h homepage grace period) but was sold out
        event = Event.objects.create(
            show=self.show,
            admission=timezone.now() - timedelta(hours=2),
            begin=timezone.now() - timedelta(hours=1),
            reservation_capacity=1,
            open_for_reservation=True,
        )
        res1 = Reservation.objects.create(
            event=event, first_name="A", last_name="B", email="a@example.com"
        )
        Payment.objects.create(
            reservation=res1, total=15, custom_ticket_price=15, status=Payment.Status.COMPLETED
        )
        res2 = Reservation.objects.create(
            event=event, first_name="C", last_name="D", email="c@example.com"
        )
        Payment.objects.create(
            reservation=res2, total=15, custom_ticket_price=15, status=Payment.Status.COMPLETED
        )

        self.assertTrue(self.show.sold_out())

    def test_sold_out_false_for_event_past_grace_period_even_if_sold_out(self) -> None:
        from reservations.models import Payment, Reservation

        # Event began 5h ago (past the 4h homepage grace period): no longer relevant for display
        event = Event.objects.create(
            show=self.show,
            admission=timezone.now() - timedelta(hours=6),
            begin=timezone.now() - timedelta(hours=5),
            reservation_capacity=1,
            open_for_reservation=True,
        )
        res1 = Reservation.objects.create(
            event=event, first_name="A", last_name="B", email="a@example.com"
        )
        Payment.objects.create(
            reservation=res1, total=15, custom_ticket_price=15, status=Payment.Status.COMPLETED
        )
        res2 = Reservation.objects.create(
            event=event, first_name="C", last_name="D", email="c@example.com"
        )
        Payment.objects.create(
            reservation=res2, total=15, custom_ticket_price=15, status=Payment.Status.COMPLETED
        )

        self.assertFalse(self.show.sold_out())


# ---------------------------------------------------------------------------
# Show managers
# ---------------------------------------------------------------------------


class ShowManagerTest(TestCase):
    def setUp(self) -> None:
        self.upcoming_show = make_show(title="Upcoming")
        make_event(self.upcoming_show, offset_days=5)

        self.past_show = make_show(title="Past")
        make_event(self.past_show, offset_days=-5)

        self.unscheduled_show = make_show(title="Unscheduled")

    def test_upcoming_includes_shows_with_future_events(self) -> None:
        self.assertIn(self.upcoming_show, UpcomingShow.objects.all())

    def test_upcoming_excludes_past_only_shows(self) -> None:
        self.assertNotIn(self.past_show, UpcomingShow.objects.all())

    def test_upcoming_excludes_unscheduled(self) -> None:
        self.assertNotIn(self.unscheduled_show, UpcomingShow.objects.all())

    def test_past_includes_shows_with_only_past_events(self) -> None:
        self.assertIn(self.past_show, PastShow.objects.all())

    def test_past_excludes_upcoming(self) -> None:
        self.assertNotIn(self.upcoming_show, PastShow.objects.all())

    def test_unscheduled_includes_shows_with_no_events(self) -> None:
        self.assertIn(self.unscheduled_show, UnscheduledShow.objects.all())

    def test_unscheduled_excludes_shows_with_events(self) -> None:
        self.assertNotIn(self.upcoming_show, UnscheduledShow.objects.all())
        self.assertNotIn(self.past_show, UnscheduledShow.objects.all())


# ---------------------------------------------------------------------------
# Site-wide views
# ---------------------------------------------------------------------------


class SiteViewsTest(TestCase):
    def test_home_returns_200(self) -> None:
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)

    def test_home_with_upcoming_show(self) -> None:
        show = make_show()
        make_event(show)
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIn("upcoming_shows", data)
        self.assertEqual(len(data["upcoming_shows"]), 1)
        self.assertEqual(data["upcoming_shows"][0]["title"], "Test Show")

    def test_home_limits_to_six_shows(self) -> None:
        """Homepage should only return 6 shows even if more exist."""
        for i in range(10):
            show = make_show(title=f"Show {i}")
            make_event(show, offset_days=i + 1)
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(len(data["upcoming_shows"]), 6)

    def test_all_shows_returns_all(self) -> None:
        """The /shows/ endpoint should return all upcoming shows."""
        for i in range(10):
            show = make_show(title=f"Show {i}")
            make_event(show, offset_days=i + 1)
        response = self.client.get("/shows/")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(len(data["upcoming_shows"]), 10)

    def test_all_shows_excludes_private(self) -> None:
        """Private shows should not appear in /shows/."""
        public_show = make_show(title="Public", private=False)
        private_show = make_show(title="Private", private=True)
        make_event(public_show)
        make_event(private_show)
        response = self.client.get("/shows/")
        data = response.json()
        titles = [s["title"] for s in data["upcoming_shows"]]
        self.assertIn("Public", titles)
        self.assertNotIn("Private", titles)


# ---------------------------------------------------------------------------
# Show stats
# ---------------------------------------------------------------------------


class ShowAdminQuerysetTest(TestCase):
    def _admin_show(self, show: Show) -> Show:
        from django.contrib.admin import AdminSite
        from django.test import RequestFactory

        from shows.admin import ShowAdmin

        request = RequestFactory().get("/")
        return ShowAdmin(Show, AdminSite()).get_queryset(request).get(pk=show.pk)

    def test_prefetched_events_count_guest_list_toward_sold_out(self) -> None:
        show = make_show()
        event = make_event(show)
        Event.objects.filter(pk=event.pk).update(reservation_capacity=1)
        make_payment(make_reservation(event))
        make_reservation(event, free_entrance=True)

        admin_show = self._admin_show(show)
        with self.assertNumQueries(0):
            (prefetched,) = admin_show.events.all()
            self.assertEqual(prefetched.annotated_reservation_count, 2)
            self.assertTrue(admin_show.sold_out())


class GetShowStatsViewTest(TestCase):
    def setUp(self) -> None:
        self.show = make_show(title="Stats Show")
        self.token = make_stats_token(self.show)

    def get_stats(self, *, token: str | None = None, show: Show | None = None):
        show = show or self.show
        params = {} if token is None else {"token": token}
        return self.client.get(f"/shows/{show.pk}/stats", params)

    def test_requires_token(self) -> None:
        response = self.get_stats()
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json(), {"error": "Missing token"})

    def test_rejects_invalid_token(self) -> None:
        response = self.get_stats(token="not-a-valid-token")
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json(), {"error": "Invalid token"})

    def test_rejects_token_for_another_show(self) -> None:
        other_show = make_show(title="Other Show")
        response = self.get_stats(token=make_stats_token(other_show))
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json(), {"error": "Invalid token"})

    def test_returns_404_for_unknown_show(self) -> None:
        response = self.client.get("/shows/999999/stats", {"token": self.token})
        self.assertEqual(response.status_code, 404)

    def test_rejects_expired_show(self) -> None:
        make_event(self.show, offset_days=-8)
        response = self.get_stats(token=self.token)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json(), {"error": "Token expired"})

    def test_returns_empty_stats_for_show_without_events(self) -> None:
        response = self.get_stats(token=self.token)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                "show_title": "Stats Show",
                "events": [],
                "totals": {
                    "reservation_capacity": 0,
                    "sold_tickets": 0,
                    "guest_list_tickets": 0,
                    "guest_list_allowance": 0,
                    "reduced_tickets": 0,
                    "reduced_ticket_allowance": 0,
                    "total_tickets": 0,
                    "revenue": 0.0,
                },
            },
        )

    def test_returns_stats_for_all_events_in_admission_order(self) -> None:
        past_event = make_event(self.show, offset_days=-1)
        future_event = make_event(self.show, offset_days=7)

        past_reservation = make_reservation(past_event, email="past@example.com")
        Guest.objects.create(
            reservation=past_reservation,
            first_name="Guest",
            last_name="User",
        )
        make_payment(past_reservation, total=Decimal("30.00"))

        second_past_reservation = make_reservation(past_event, email="second@example.com")
        make_payment(second_past_reservation, total=Decimal("20.00"))

        pending_reservation = make_reservation(future_event, email="pending@example.com")
        make_payment(pending_reservation, total=Decimal("100.00"), status=Payment.Status.PENDING)

        response = self.get_stats(token=self.token)
        self.assertEqual(response.status_code, 200)

        data = response.json()
        self.assertEqual(data["show_title"], "Stats Show")
        self.assertEqual(
            [event["id"] for event in data["events"]],
            [past_event.id, future_event.id],
        )

        past_stats, future_stats = data["events"]
        self.assertEqual(past_stats["reservation_capacity"], 150)
        self.assertEqual(past_stats["sold_tickets"], 3)
        self.assertEqual(past_stats["total_tickets"], 3)
        self.assertEqual(past_stats["revenue"], 50.0)

        self.assertEqual(future_stats["reservation_capacity"], 150)
        self.assertEqual(future_stats["sold_tickets"], 0)
        self.assertEqual(future_stats["total_tickets"], 0)
        self.assertEqual(future_stats["revenue"], 0)

        self.assertEqual(
            data["totals"],
            {
                "reservation_capacity": 300,
                "sold_tickets": 3,
                "guest_list_tickets": 0,
                "guest_list_allowance": 20,
                "reduced_tickets": 0,
                "reduced_ticket_allowance": 40,
                "total_tickets": 3,
                "revenue": 50.0,
            },
        )

    def test_counts_guest_list_and_reduced_tickets(self) -> None:
        event = make_event(self.show)
        event.guest_list_allowance = 5
        event.reduced_ticket_allowance = 8
        event.save()
        other_event = make_event(self.show, offset_days=8)

        # Guest list: free, no payment; purchaser + 1 guest = 2 tickets.
        guest_list = make_reservation(event, free_entrance=True)
        Guest.objects.create(reservation=guest_list, first_name="Plus", last_name="One")

        # Reduced, paid: purchaser + 2 guests = 3 tickets.
        reduced = make_reservation(event, reduced_ticket=True)
        for i in range(2):
            Guest.objects.create(reservation=reduced, first_name=f"G{i}", last_name="R")
        make_payment(reduced, total=Decimal("30.00"))

        # Reduced but unpaid / abandoned: not counted.
        make_payment(make_reservation(event, reduced_ticket=True), status=Payment.Status.PENDING)
        make_payment(make_reservation(event, reduced_ticket=True), status=Payment.Status.ABANDONED)

        # Regular paid reservation: counted in neither.
        make_payment(make_reservation(event))

        # Another event's guest list does not leak.
        make_reservation(other_event, free_entrance=True)

        data = self.get_stats(token=self.token).json()
        event_stats, other_stats = data["events"]

        self.assertEqual(event_stats["guest_list_tickets"], 2)
        self.assertEqual(event_stats["guest_list_allowance"], 5)
        self.assertEqual(event_stats["reduced_tickets"], 3)
        self.assertEqual(event_stats["reduced_ticket_allowance"], 8)
        # Regular paid tickets only; reduced and guest list have their own columns.
        self.assertEqual(event_stats["sold_tickets"], 1)
        # 1 sold + 3 reduced + 2 guest list.
        self.assertEqual(event_stats["total_tickets"], 6)
        self.assertEqual(other_stats["guest_list_tickets"], 1)
        self.assertEqual(other_stats["reduced_tickets"], 0)

        self.assertEqual(data["totals"]["guest_list_tickets"], 3)
        self.assertEqual(data["totals"]["guest_list_allowance"], 15)
        self.assertEqual(data["totals"]["reduced_tickets"], 3)
        self.assertEqual(data["totals"]["reduced_ticket_allowance"], 28)
        self.assertEqual(data["totals"]["sold_tickets"], 1)
        self.assertEqual(data["totals"]["total_tickets"], 7)
        for stats in [*data["events"], data["totals"]]:
            self.assertEqual(
                stats["total_tickets"],
                stats["sold_tickets"] + stats["reduced_tickets"] + stats["guest_list_tickets"],
            )


# ---------------------------------------------------------------------------
# Image processing
# ---------------------------------------------------------------------------


def make_jpeg_bytes(width: int, height: int) -> BytesIO:
    buf = BytesIO()
    Image.new("RGB", (width, height), color="green").save(buf, format="JPEG")
    buf.seek(0)
    return buf


def make_jpeg_upload(width: int, height: int, name: str = "pic.jpg") -> SimpleUploadedFile:
    return SimpleUploadedFile(
        name, make_jpeg_bytes(width, height).read(), content_type="image/jpeg"
    )


class TestProcessImage:
    """Tests for process_image function - no database needed."""

    def test_returns_webp(self) -> None:
        result = process_image(make_jpeg_bytes(800, 800), max_width=900, crop=True)
        assert Image.open(result).format == "WEBP"

    def test_crops_wide_image_to_square(self) -> None:
        result = process_image(make_jpeg_bytes(800, 400), max_width=900, crop=True)
        img = Image.open(result)
        assert img.width == img.height
        assert img.width == 400

    def test_crops_tall_image_to_square(self) -> None:
        result = process_image(make_jpeg_bytes(400, 800), max_width=900, crop=True)
        img = Image.open(result)
        assert img.width == img.height
        assert img.width == 400

    def test_resizes_down_to_max_width(self) -> None:
        result = process_image(make_jpeg_bytes(2000, 2000), max_width=900, crop=True)
        img = Image.open(result)
        assert img.width == 900
        assert img.height == 900

    def test_does_not_upscale_below_max_width(self) -> None:
        result = process_image(make_jpeg_bytes(300, 300), max_width=900, crop=True)
        assert Image.open(result).width == 300

    def test_crop_false_preserves_aspect_ratio(self) -> None:
        result = process_image(make_jpeg_bytes(1600, 900), max_width=1600, crop=False)
        img = Image.open(result)
        assert (img.width, img.height) == (1600, 900)

    def test_crop_false_still_resizes_down(self) -> None:
        result = process_image(make_jpeg_bytes(2000, 1000), max_width=1600, crop=False)
        img = Image.open(result)
        assert (img.width, img.height) == (1600, 800)


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class ShowSaveImageProcessingTest(TestCase):
    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(settings.MEDIA_ROOT, ignore_errors=True)
        super().tearDownClass()

    def make_show(self, **kwargs: Any) -> Show:
        defaults = dict(
            title="Image Show",
            description="A description",
            cast="A cast",
            card_image=make_jpeg_upload(800, 400, name="card.jpg"),
            banner_image=make_jpeg_upload(2000, 1000, name="banner.jpg"),
            private=False,
        )
        defaults.update(kwargs)
        return Show.objects.create(**defaults)

    def test_card_image_converted_to_webp(self) -> None:
        show = self.make_show()
        self.assertTrue(show.card_image.name.endswith(".webp"))
        self.assertEqual(Image.open(show.card_image).format, "WEBP")

    def test_banner_image_converted_to_webp(self) -> None:
        show = self.make_show()
        self.assertTrue(show.banner_image.name.endswith(".webp"))
        self.assertEqual(Image.open(show.banner_image).format, "WEBP")

    def test_card_image_cropped_square_and_capped_at_max_width(self) -> None:
        show = self.make_show(card_image=make_jpeg_upload(3000, 3000, name="big.jpg"))
        img = Image.open(show.card_image)
        self.assertEqual(img.width, img.height)
        self.assertEqual(img.width, Show.CARD_IMAGE_MAX_WIDTH)

    def test_banner_image_not_cropped_to_square(self) -> None:
        show = self.make_show()
        img = Image.open(show.banner_image)
        self.assertEqual((img.width, img.height), (1600, 800))

    def test_save_without_banner_image(self) -> None:
        show = self.make_show(banner_image="")
        self.assertFalse(show.banner_image)
        self.assertTrue(show.card_image.name.endswith(".webp"))

    def test_reprocessing_is_skipped_for_existing_webp(self) -> None:
        show = self.make_show()
        processed_name = show.card_image.name
        show.title = "Renamed"
        show.save()
        show.refresh_from_db()
        self.assertEqual(show.card_image.name, processed_name)
