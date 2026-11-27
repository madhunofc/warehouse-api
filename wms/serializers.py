import re

from rest_framework import serializers

from .models import COLUMNS, ROWS, Location, Movement, Pallet, Role, Shuttle, User

ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_\-]*$")
LOCATION_RE = re.compile(rf"^[{COLUMNS}][1-{max(ROWS)}]$")


def validate_password_policy(value):
    if not 8 <= len(value) <= 128 or re.search(r"\s", value):
        raise serializers.ValidationError("Password must be 8-128 characters with no spaces.")
    return value


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(max_length=128, trim_whitespace=False)


class PalletSerializer(serializers.ModelSerializer):
    location = serializers.CharField(source="location.code", default=None, read_only=True)

    class Meta:
        model = Pallet
        fields = ["id", "pallet_number", "barcode", "product_name", "quantity", "location",
                  "loaded_at", "loaded_by"]


class LoadSerializer(serializers.Serializer):
    pallet_number = serializers.CharField(max_length=32)
    barcode = serializers.CharField(max_length=64, min_length=4)
    product_name = serializers.CharField(max_length=120)
    quantity = serializers.IntegerField(min_value=1, max_value=100000)
    location = serializers.CharField(max_length=2)

    def validate_pallet_number(self, v):
        v = v.strip().upper()
        if not ID_RE.match(v):
            raise serializers.ValidationError("Use letters, digits, '-' or '_' only.")
        return v

    def validate_barcode(self, v):
        v = v.strip().upper()
        if not ID_RE.match(v) or len(v) < 4:
            raise serializers.ValidationError("Use at least 4 letters, digits, '-' or '_'.")
        return v

    def validate_product_name(self, v):
        v = " ".join(v.split())
        if not v:
            raise serializers.ValidationError("Product name is required.")
        return v

    def validate_location(self, v):
        v = v.strip().upper()
        if not LOCATION_RE.match(v):
            raise serializers.ValidationError("Location must look like B2 (columns A-E, rows 1-5).")
        return v


class MovementSerializer(serializers.ModelSerializer):
    class Meta:
        model = Movement
        fields = ["id", "kind", "pallet_number", "barcode", "product_name", "quantity",
                  "location_code", "performed_by", "created_at"]


class ShuttleSerializer(serializers.ModelSerializer):
    class Meta:
        model = Shuttle
        fields = ["identifier", "status", "battery_percent", "updated_at"]


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "username", "role", "is_active", "date_joined"]


class UserCreateSerializer(serializers.Serializer):
    username = serializers.RegexField(r"^[A-Za-z0-9_.\-]{3,50}$", error_messages={
        "invalid": "3-50 characters: letters, digits, '.', '_' or '-'."})
    password = serializers.CharField(trim_whitespace=False, validators=[validate_password_policy])
    role = serializers.ChoiceField(choices=[Role.AUDITOR, Role.TECHNICIAN])

    def validate_username(self, v):
        if User.objects.filter(username__iexact=v).exists():
            raise serializers.ValidationError("This username is already taken.")
        return v


class UserUpdateSerializer(serializers.Serializer):
    password = serializers.CharField(required=False, trim_whitespace=False, validators=[validate_password_policy])
    role = serializers.ChoiceField(choices=[Role.AUDITOR, Role.TECHNICIAN], required=False)
    is_active = serializers.BooleanField(required=False)


def location_payload(loc, pallet):
    return {
        "code": loc.code, "column": loc.column, "row": loc.row, "is_transfer": loc.is_transfer,
        "occupied": pallet is not None,
        "pallet": PalletSerializer(pallet).data if pallet else None,
    }
