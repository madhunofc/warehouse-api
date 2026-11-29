"""Warehouse business logic: load, unload, counts and occupancy history."""
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from .errors import WarehouseError
from .models import COLUMNS, ROWS, TRANSFER_POINT, Location, Movement, OccupancySnapshot, Pallet

STORAGE_TOTAL = len(COLUMNS) * len(ROWS) - 1  # 24


# FEATURE: Grid setup - creates the 25 cells (A1 = transfer point) once; safe to run repeatedly.
def ensure_locations():
    """Idempotently create the 25 grid cells."""
    for row in ROWS:
        for col in COLUMNS:
            code = f"{col}{row}"
            Location.objects.get_or_create(
                code=code, defaults={"column": col, "row": row, "is_transfer": code == TRANSFER_POINT}
            )


def today():
    return timezone.now().date()  # TIME_ZONE is UTC


def current_counts():
    occupied = Pallet.objects.filter(unloaded_at__isnull=True, location__isnull=False).count()
    return {"total_storage": STORAGE_TOTAL, "occupied": occupied, "free": STORAGE_TOTAL - occupied}


# FEATURE: Occupancy history (write side) - after every load/unload, saves today's counts so the day's last
# value is its end-of-day figure.
def record_snapshot():
    """Upsert today's row with the live counts (called after every stock operation)."""
    c = current_counts()
    OccupancySnapshot.objects.update_or_create(
        date=today(), defaults={"occupied": c["occupied"], "free": c["free"]}
    )


# FEATURE: Occupancy history (read side) - builds the last 7 UTC days for the dashboard chart;
# today is live, quiet days repeat the previous value.
def occupancy_history(days=7):
    """Last `days` UTC days, oldest first. Today is always the live value.

    A past day with no stored row (nobody operated that day) carries forward the previous
    known end-of-day value, which is correct because occupancy cannot change without an operation.
    """
    end = today()
    start = end - timedelta(days=days - 1)
    stored = {s.date: s for s in OccupancySnapshot.objects.filter(date__lte=end)}
    prior = [d for d in stored if d < start]
    last = stored[max(prior)].occupied if prior else None
    live = current_counts()
    out = []
    for i in range(days):
        d = start + timedelta(days=i)
        if d == end:
            occ = live["occupied"]
        elif d in stored:
            occ = stored[d].occupied
        elif last is not None:
            occ = last
        else:
            occ = live["occupied"] if not stored else min(stored.values(), key=lambda s: s.date).occupied
        last = occ
        out.append({"date": d.isoformat(), "occupied": occ, "free": STORAGE_TOTAL - occ})
    return out


# FEATURE: Load pallet - one atomic step: checks the cell is a free storage cell and the pallet/barcode are
# not already in stock, then saves the pallet, audit entry and snapshot together (all or nothing).
def load_pallet(user, data):
    """Palletize at A1 and shuttle to `data['location']` in one atomic step."""
    code = data["location"]
    try:
        with transaction.atomic():
            try:
                loc = Location.objects.select_for_update().get(code=code)
            except Location.DoesNotExist:
                raise WarehouseError(f"Location {code} does not exist.", "unknown_location", 404)
            if loc.is_transfer:
                raise WarehouseError("A1 is the transfer point and cannot store pallets.", "transfer_point", 409)
            if Pallet.objects.filter(location=loc).exists():
                raise WarehouseError(f"Location {code} is already occupied.", "location_occupied", 409)
            if Pallet.objects.filter(unloaded_at__isnull=True, pallet_number=data["pallet_number"]).exists():
                raise WarehouseError(
                    f"Pallet {data['pallet_number']} is already in the warehouse.", "duplicate_pallet", 409
                )
            if Pallet.objects.filter(unloaded_at__isnull=True, barcode=data["barcode"]).exists():
                raise WarehouseError(f"Barcode {data['barcode']} is already in the warehouse.", "duplicate_barcode", 409)
            now = timezone.now()
            pallet = Pallet.objects.create(
                pallet_number=data["pallet_number"],
                barcode=data["barcode"],
                product_name=data["product_name"],
                quantity=data["quantity"],
                location=loc,
                loaded_at=now,
                loaded_by=user.username,
            )
            Movement.objects.create(
                kind=Movement.Kind.LOAD, pallet_number=pallet.pallet_number, barcode=pallet.barcode,
                product_name=pallet.product_name, quantity=pallet.quantity, location_code=code,
                performed_by=user.username, created_at=now,
            )
            record_snapshot()
    except IntegrityError:
        # A concurrent request won the race and tripped a unique constraint.
        raise WarehouseError("Another operation changed the warehouse. Please refresh and retry.", "conflict", 409)
    return pallet


# FEATURE: Unload - one atomic step: marks the pallet as left, clears the cell and records the movement
# and snapshot. Fails with 409 if the cell is empty or is A1.
def unload_location(user, code):
    """Return the pallet at `code` to A1; it leaves warehouse stock."""
    with transaction.atomic():
        try:
            loc = Location.objects.select_for_update().get(code=code)
        except Location.DoesNotExist:
            raise WarehouseError(f"Location {code} does not exist.", "unknown_location", 404)
        if loc.is_transfer:
            raise WarehouseError("A1 is the transfer point; there is nothing to unload.", "transfer_point", 409)
        pallet = Pallet.objects.filter(location=loc, unloaded_at__isnull=True).first()
        if pallet is None:
            raise WarehouseError(f"Location {code} is already empty.", "location_empty", 409)
        now = timezone.now()
        pallet.location = None
        pallet.unloaded_at = now
        pallet.unloaded_from = code
        pallet.save(update_fields=["location", "unloaded_at", "unloaded_from"])
        Movement.objects.create(
            kind=Movement.Kind.UNLOAD, pallet_number=pallet.pallet_number, barcode=pallet.barcode,
            product_name=pallet.product_name, quantity=pallet.quantity, location_code=code,
            performed_by=user.username, created_at=now,
        )
        record_snapshot()
    return pallet
