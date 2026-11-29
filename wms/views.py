from django.contrib.auth import authenticate
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from rest_framework import status
from rest_framework.authtoken.models import Token
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from . import services
from .errors import WarehouseError
from .models import Location, Movement, Pallet, Role, Shuttle, User
from .permissions import CanOperateStock, CanViewDashboard, IsAdmin
from .serializers import (LoadSerializer, LoginSerializer, MovementSerializer, PalletSerializer,
                          ShuttleSerializer, UserCreateSerializer, UserSerializer,
                          UserUpdateSerializer, location_payload)


def user_payload(user):
    return {"id": user.id, "username": user.username, "role": user.role}


# ---- auth -----------------------------------------------------------------

class LoginView(APIView):
    # FEATURE: Authentication - checks username/password and returns a token.
    # Wrong user, wrong password and disabled account all give the same message so accounts can't be probed.
    # Rate-limited by the "login" throttle scope.
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"

    def post(self, request):
        s = LoginSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        user = authenticate(username=s.validated_data["username"], password=s.validated_data["password"])
        if user is None or not user.is_active:
            # One message for unknown user / wrong password / disabled account.
            raise WarehouseError("Invalid username or password.", "invalid_credentials", 401)
        token, _ = Token.objects.get_or_create(user=user)
        return Response({"token": token.key, "user": user_payload(user)})


class LogoutView(APIView):
    # FEATURE: Authentication - logout deletes the caller's token so it stops working immediately.
    # The UI also forgets the token locally.
    def post(self, request):
        Token.objects.filter(user=request.user).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    # FEATURE: Authentication - returns the current user and role.
    # The UI calls this on page load to restore a session and to learn which pages to show.
    def get(self, request):
        return Response(user_payload(request.user))


# ---- warehouse ------------------------------------------------------------

class MapView(APIView):
    # FEATURE: Warehouse map - returns all 25 cells with pallet details and counts in one response.
    # Open to every logged-in role; the UI polls it every 3 s to stay in sync.
    """Whole floor in one response; the UI polls this."""

    def get(self, request):
        pallets = {p.location_id: p for p in Pallet.objects.filter(unloaded_at__isnull=True,
                                                                   location__isnull=False).select_related("location")}
        locations = [location_payload(loc, pallets.get(loc.id)) for loc in Location.objects.all()]
        return Response({"locations": locations, "summary": services.current_counts(),
                         "server_time": timezone.now()})


class LoadView(APIView):
    # FEATURE: Load pallet - validates input, then services.load_pallet does the atomic load.
    # Technician/admin only; business-rule failures come back as 409 with a code.
    permission_classes = [CanOperateStock]

    def post(self, request):
        s = LoadSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        pallet = services.load_pallet(request.user, s.validated_data)
        return Response(PalletSerializer(pallet).data, status=status.HTTP_201_CREATED)


class UnloadView(APIView):
    # FEATURE: Unload - takes the pallet at a location back to A1 and out of stock (services.unload_location).
    # Technician/admin only.
    permission_classes = [CanOperateStock]

    def post(self, request, code):
        pallet = services.unload_location(request.user, code.upper())
        return Response({"pallet_number": pallet.pallet_number, "location": pallet.unloaded_from,
                         "message": f"Pallet {pallet.pallet_number} returned to A1 and removed from stock."})


class ShuttleView(APIView):
    # FEATURE: Shuttle status - read-only identifier, status and battery from the database.
    # Open to every logged-in role.
    def get(self, request):
        shuttle = Shuttle.objects.order_by("id").first()
        if shuttle is None:
            raise WarehouseError("No shuttle is configured.", "not_found", 404)
        return Response(ShuttleSerializer(shuttle).data)


class DashboardView(APIView):
    # FEATURE: Auditor dashboard - counts, 7-day occupancy history, pallets in stock and recent activity.
    # Auditor/admin only; read-only.
    permission_classes = [CanViewDashboard]

    def get(self, request):
        in_stock = Pallet.objects.filter(unloaded_at__isnull=True, location__isnull=False)
        counts = services.current_counts()
        day_start = timezone.now().replace(hour=0, minute=0, second=0, microsecond=0)
        moves_today = Movement.objects.filter(created_at__gte=day_start)
        pallets = in_stock.select_related("location").order_by("location__row", "location__column")
        return Response({
            "summary": {**counts,
                        "utilisation_percent": round(100 * counts["occupied"] / counts["total_storage"], 1),
                        "total_quantity": in_stock.aggregate(t=Sum("quantity"))["t"] or 0,
                        "loaded_today": moves_today.filter(kind="load").count(),
                        "unloaded_today": moves_today.filter(kind="unload").count()},
            "history": services.occupancy_history(7),
            "pallets": PalletSerializer(pallets, many=True).data,
            "recent_movements": MovementSerializer(Movement.objects.all()[:15], many=True).data,
        })


# ---- user administration --------------------------------------------------

class UserListView(APIView):
    # FEATURE: User administration (list/create) - admin only.
    # New users can only be auditors or technicians; password rules are in serializers.py.
    permission_classes = [IsAdmin]

    def get(self, request):
        return Response(UserSerializer(User.objects.order_by("username"), many=True).data)

    def post(self, request):
        s = UserCreateSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        user = User.objects.create_user(username=d["username"], password=d["password"], role=d["role"])
        return Response(UserSerializer(user).data, status=status.HTTP_201_CREATED)


class UserDetailView(APIView):
    # FEATURE: User administration (change role, reset password, disable, remove) - admin only.
    # Admin accounts and your own account are protected; any change revokes that user's token.
    permission_classes = [IsAdmin]

    def _get(self, pk):
        try:
            return User.objects.get(pk=pk)
        except User.DoesNotExist:
            raise WarehouseError("User not found.", "not_found", 404)

    def _guard(self, request, target, action):
        if target.pk == request.user.pk:
            raise WarehouseError(f"You cannot {action} your own account.", "self_modification", 409)
        if target.role == Role.ADMIN:
            raise WarehouseError(f"Admin accounts cannot be {action}d here.", "admin_protected", 409)

    def patch(self, request, pk):
        user = self._get(pk)
        s = UserUpdateSerializer(data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        if "password" in d:  # resetting an admin's own password is allowed; others' admin accounts are not
            if target_is_other_admin(request, user):
                raise WarehouseError("Admin accounts cannot be modified here.", "admin_protected", 409)
        if "role" in d or "is_active" in d:
            self._guard(request, user, "modify")
        with transaction.atomic():
            if "password" in d:
                user.set_password(d["password"])
            if "role" in d:
                user.role = d["role"]
            if "is_active" in d:
                user.is_active = d["is_active"]
            user.save()
            if "password" in d or d.get("is_active") is False or "role" in d:
                Token.objects.filter(user=user).delete()  # force re-login with the new state
        return Response(UserSerializer(user).data)

    def delete(self, request, pk):
        user = self._get(pk)
        self._guard(request, user, "delete")
        user.delete()  # movements keep a username snapshot, so history is preserved
        return Response(status=status.HTTP_204_NO_CONTENT)


def target_is_other_admin(request, user):
    return user.role == Role.ADMIN and user.pk != request.user.pk
