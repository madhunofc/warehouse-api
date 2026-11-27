"""Idempotent demo setup: grid, shuttle, demo accounts (from EVAL_* env), sample stock and history.

Safe to re-run: accounts are created/updated by username, stock and history are only
seeded into an *empty* database, and nothing is ever deleted.
"""
import os
from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from wms import services
from wms.models import Movement, OccupancySnapshot, Pallet, Role, Shuttle, User

# (role, env prefix, hosted default username)
ACCOUNTS = [
    (Role.ADMIN, "ADMIN", "demo_admin"),
    (Role.AUDITOR, "AUDITOR", "demo_auditor"),
    (Role.TECHNICIAN, "TECHNICIAN", "demo_technician"),
]

# Fixed sample stock: (pallet, barcode, product, qty, location)
SAMPLE_PALLETS = [
    ("PAL-1001", "BC100100001", "Cordless Drill", 40, "B1"),
    ("PAL-1002", "BC100100002", "LED Bulb 9W", 500, "C1"),
    ("PAL-1003", "BC100100003", "Safety Gloves", 250, "D2"),
    ("PAL-1004", "BC100100004", "Copper Wire 2mm", 60, "A3"),
    ("PAL-1005", "BC100100005", "Hex Bolt M8", 1200, "B3"),
    ("PAL-1006", "BC100100006", "Paint 5L White", 80, "E3"),
    ("PAL-1007", "BC100100007", "Packing Tape", 300, "C4"),
    ("PAL-1008", "BC100100008", "Pallet Wrap", 150, "D5"),
]

# Occupied-count at the end of each of the 6 days before today (oldest first), 0 - 24.
HISTORY_BEFORE_TODAY = [3, 5, 6, 9, 7, 6]


class Command(BaseCommand):
    help = "Create grid, shuttle, demo accounts and (on an empty database) sample stock/history."

    def handle(self, *args, **opts):
        services.ensure_locations()
        self.seed_accounts()
        Shuttle.objects.get_or_create(identifier="SHUTTLE-01", defaults={"status": "Idle", "battery_percent": 87})
        if not Pallet.objects.exists() and not Movement.objects.exists():
            self.seed_stock()
        self.seed_history()
        self.stdout.write(self.style.SUCCESS("Demo data ready."))

    def seed_accounts(self):
        missing = []
        for role, prefix, default_name in ACCOUNTS:
            username = os.environ.get(f"EVAL_{prefix}_USERNAME") or default_name
            password = os.environ.get(f"EVAL_{prefix}_PASSWORD")
            if not password:
                missing.append(f"EVAL_{prefix}_PASSWORD")
                continue
            user, _ = User.objects.get_or_create(username=username, defaults={"role": role})
            user.role, user.is_active = role, True
            user.set_password(password)
            user.save()
            self.stdout.write(f"  account {username} ({role})")
        if missing:
            raise CommandError("Set these environment variables first: " + ", ".join(missing))

    def seed_stock(self):
        from wms.models import Location
        now = timezone.now()
        for number, barcode, product, qty, code in SAMPLE_PALLETS:
            Pallet.objects.create(pallet_number=number, barcode=barcode, product_name=product, quantity=qty,
                                  location=Location.objects.get(code=code), loaded_at=now, loaded_by="seed")
            Movement.objects.create(kind="load", pallet_number=number, barcode=barcode, product_name=product,
                                    quantity=qty, location_code=code, performed_by="seed", created_at=now)

    def seed_history(self):
        """Past six days are synthetic fixed values; today mirrors the live state."""
        today = services.today()
        for i, occupied in enumerate(HISTORY_BEFORE_TODAY):
            day = today - timedelta(days=len(HISTORY_BEFORE_TODAY) - i)
            OccupancySnapshot.objects.get_or_create(
                date=day, defaults={"occupied": occupied, "free": services.STORAGE_TOTAL - occupied})
        services.record_snapshot()
