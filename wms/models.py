from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models import Q

TRANSFER_POINT = "A1"
COLUMNS = "ABCDE"
ROWS = range(1, 6)


class Role(models.TextChoices):
    ADMIN = "admin", "Admin"
    AUDITOR = "auditor", "Auditor"
    TECHNICIAN = "technician", "Technician"


# FEATURE: Users and roles - Django user plus a role (admin/auditor/technician) used by permissions.py.
class User(AbstractUser):
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.AUDITOR)

    first_name = None
    last_name = None
    REQUIRED_FIELDS = []  # email stays on the model (unused) so create_user() works


# FEATURE: Grid locations - the 25 cells A1-E5; A1 is flagged as the transfer point.
class Location(models.Model):
    """One cell of the 5x5 grid. A1 is the transfer point; the other 24 are storage."""

    code = models.CharField(max_length=2, unique=True)
    column = models.CharField(max_length=1)
    row = models.PositiveSmallIntegerField()
    is_transfer = models.BooleanField(default=False)

    class Meta:
        ordering = ["row", "column"]

    def __str__(self):
        return self.code


# FEATURE: Pallets - one row per pallet ever loaded; in stock while unloaded_at is empty.
class Pallet(models.Model):
    """A pallet record. In stock while `unloaded_at` is NULL (and `location` is set).

    Unloaded pallets are kept as history (location cleared) so past activity stays auditable.
    """

    pallet_number = models.CharField(max_length=32)
    barcode = models.CharField(max_length=64)
    product_name = models.CharField(max_length=120)
    quantity = models.PositiveIntegerField()
    location = models.OneToOneField(
        Location, null=True, blank=True, on_delete=models.PROTECT, related_name="pallet"
    )
    loaded_at = models.DateTimeField()
    loaded_by = models.CharField(max_length=150)
    unloaded_at = models.DateTimeField(null=True, blank=True)
    unloaded_from = models.CharField(max_length=2, blank=True)

    class Meta:
        constraints = [
            # Identifiers only need to be unique among pallets currently in the warehouse,
            # so a pallet/barcode can be re-used after it has left.
            models.UniqueConstraint(
                fields=["pallet_number"], condition=Q(unloaded_at__isnull=True), name="uniq_instock_pallet_number"
            ),
            models.UniqueConstraint(
                fields=["barcode"], condition=Q(unloaded_at__isnull=True), name="uniq_instock_barcode"
            ),
            models.CheckConstraint(condition=Q(quantity__gte=1), name="pallet_quantity_positive"),
        ]


# FEATURE: Audit trail - append-only record of every load/unload, with the username kept as text.
class Movement(models.Model):
    """Append-only audit trail of load/unload operations."""

    class Kind(models.TextChoices):
        LOAD = "load", "Load"
        UNLOAD = "unload", "Unload"

    kind = models.CharField(max_length=10, choices=Kind.choices)
    pallet_number = models.CharField(max_length=32)
    barcode = models.CharField(max_length=64)
    product_name = models.CharField(max_length=120)
    quantity = models.PositiveIntegerField()
    location_code = models.CharField(max_length=2)
    performed_by = models.CharField(max_length=150)  # username snapshot survives user deletion
    created_at = models.DateTimeField()

    class Meta:
        ordering = ["-created_at", "-id"]


# FEATURE: Shuttle status - the single shuttle's identifier, status and battery shown on the Shuttle page.
class Shuttle(models.Model):
    identifier = models.CharField(max_length=32, unique=True)
    status = models.CharField(max_length=20, default="Idle")
    battery_percent = models.PositiveSmallIntegerField(default=100)
    updated_at = models.DateTimeField(auto_now=True)


# FEATURE: Occupancy history - one row per UTC day with occupied/free counts for the dashboard chart.
class OccupancySnapshot(models.Model):
    """Occupancy as of the end of a UTC day (for today: the latest value so far)."""

    date = models.DateField(unique=True)
    occupied = models.PositiveSmallIntegerField()
    free = models.PositiveSmallIntegerField()

    class Meta:
        ordering = ["date"]
