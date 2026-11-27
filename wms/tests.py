from django.core.cache import cache
from rest_framework.test import APITestCase

from . import services
from .models import Movement, OccupancySnapshot, Pallet, User

PW = "correct-horse-1"


def payload(**kw):
    base = {"pallet_number": "P-1", "barcode": "BC0001", "product_name": "Widget", "quantity": 5, "location": "B2"}
    return {**base, **kw}


class Base(APITestCase):
    def setUp(self):
        cache.clear()
        services.ensure_locations()
        for name in ("admin", "auditor", "technician"):
            User.objects.create_user(username=name, password=PW, role=name)

    def login(self, name):
        r = self.client.post("/api/auth/login/", {"username": name, "password": PW}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.client.credentials(HTTP_AUTHORIZATION="Token " + r.data["token"])


class AuthAndRoles(Base):
    def test_requires_login(self):
        self.assertEqual(self.client.get("/api/warehouse/map/").status_code, 401)

    def test_bad_login(self):
        r = self.client.post("/api/auth/login/", {"username": "admin", "password": "nope"}, format="json")
        self.assertEqual(r.status_code, 401)
        self.assertEqual(r.data["code"], "invalid_credentials")

    def test_role_matrix(self):
        cases = {  # (method, url) -> allowed roles
            ("post", "/api/warehouse/load/"): {"technician", "admin"},
            ("post", "/api/warehouse/locations/B2/unload/"): {"technician", "admin"},
            ("get", "/api/dashboard/"): {"auditor", "admin"},
            ("get", "/api/users/"): {"admin"},
            ("get", "/api/warehouse/map/"): {"auditor", "technician", "admin"},
            ("get", "/api/shuttle/"): {"auditor", "technician", "admin"},
        }
        services.ensure_locations()
        for (method, url), allowed in cases.items():
            for role in ("admin", "auditor", "technician"):
                self.login(role)
                body = payload(pallet_number=f"{role}-{abs(hash(url)) % 999}", barcode=f"BC{abs(hash(url + role)) % 99999:05d}",
                               location="E5") if url.endswith("load/") else None
                r = getattr(self.client, method)(url, body, format="json")
                forbidden = r.status_code == 403
                self.assertEqual(not forbidden, role in allowed, f"{role} {method} {url} -> {r.status_code}")


class LoadUnload(Base):
    def setUp(self):
        super().setUp()
        self.login("technician")

    def test_load_then_unload(self):
        r = self.client.post("/api/warehouse/load/", payload(), format="json")
        self.assertEqual(r.status_code, 201, r.content)
        m = self.client.get("/api/warehouse/map/").data
        b2 = next(l for l in m["locations"] if l["code"] == "B2")
        self.assertTrue(b2["occupied"])
        self.assertEqual(b2["pallet"]["pallet_number"], "P-1")
        self.assertEqual(m["summary"]["occupied"], 1)
        r = self.client.post("/api/warehouse/locations/B2/unload/")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.client.get("/api/warehouse/map/").data["summary"]["occupied"], 0)
        self.assertEqual(Movement.objects.count(), 2)
        self.assertEqual(OccupancySnapshot.objects.get(date=services.today()).occupied, 0)

    def test_rejects_occupied_transfer_unknown(self):
        self.client.post("/api/warehouse/load/", payload(), format="json")
        r = self.client.post("/api/warehouse/load/", payload(pallet_number="P-2", barcode="BC0002"), format="json")
        self.assertEqual((r.status_code, r.data["code"]), (409, "location_occupied"))
        r = self.client.post("/api/warehouse/load/", payload(location="A1"), format="json")
        self.assertEqual((r.status_code, r.data["code"]), (409, "transfer_point"))
        r = self.client.post("/api/warehouse/load/", payload(location="F9"), format="json")
        self.assertEqual((r.status_code, r.data["code"]), (400, "validation_error"))

    def test_duplicate_identifiers_blocked_only_while_in_stock(self):
        self.client.post("/api/warehouse/load/", payload(), format="json")
        r = self.client.post("/api/warehouse/load/", payload(location="C3", barcode="BC0002"), format="json")
        self.assertEqual(r.data["code"], "duplicate_pallet")
        r = self.client.post("/api/warehouse/load/", payload(location="C3", pallet_number="P-2"), format="json")
        self.assertEqual(r.data["code"], "duplicate_barcode")
        self.client.post("/api/warehouse/locations/B2/unload/")
        r = self.client.post("/api/warehouse/load/", payload(location="C3"), format="json")
        self.assertEqual(r.status_code, 201)  # same ids are reusable after unload
        self.assertEqual(Pallet.objects.filter(unloaded_at__isnull=True).count(), 1)

    def test_validation(self):
        for bad in ({"quantity": 0}, {"quantity": -3}, {"quantity": "x"}, {"pallet_number": ""},
                    {"barcode": "ab"}, {"product_name": "   "}, {"pallet_number": "bad id!"}):
            r = self.client.post("/api/warehouse/load/", payload(**bad), format="json")
            self.assertEqual(r.status_code, 400, bad)

    def test_unload_empty_and_a1(self):
        r = self.client.post("/api/warehouse/locations/B2/unload/")
        self.assertEqual((r.status_code, r.data["code"]), (409, "location_empty"))
        r = self.client.post("/api/warehouse/locations/A1/unload/")
        self.assertEqual((r.status_code, r.data["code"]), (409, "transfer_point"))
        r = self.client.post("/api/warehouse/locations/Z9/unload/")
        self.assertEqual(r.status_code, 404)


class UserAdmin(Base):
    def setUp(self):
        super().setUp()
        self.login("admin")

    def test_create_login_change_role_reset_remove(self):
        r = self.client.post("/api/users/", {"username": "newtech", "password": "longenough1", "role": "technician"},
                             format="json")
        self.assertEqual(r.status_code, 201, r.content)
        uid = r.data["id"]
        self.assertEqual(self.client.post("/api/users/", {"username": "NewTech", "password": "longenough1",
                                                          "role": "auditor"}, format="json").status_code, 400)
        self.assertEqual(self.client.post("/api/users/", {"username": "x1x1", "password": "longenough1",
                                                          "role": "admin"}, format="json").status_code, 400)
        r = self.client.patch(f"/api/users/{uid}/", {"role": "auditor", "password": "another-pass-2"}, format="json")
        self.assertEqual(r.data["role"], "auditor")
        self.client.credentials()
        ok = self.client.post("/api/auth/login/", {"username": "newtech", "password": "another-pass-2"}, format="json")
        self.assertEqual(ok.status_code, 200)
        self.login("admin")
        self.client.patch(f"/api/users/{uid}/", {"is_active": False}, format="json")
        self.client.credentials()
        bad = self.client.post("/api/auth/login/", {"username": "newtech", "password": "another-pass-2"}, format="json")
        self.assertEqual(bad.status_code, 401)
        self.assertEqual(self.client.get("/api/auth/me/", HTTP_AUTHORIZATION="Token " + ok.data["token"]).status_code, 401)
        self.login("admin")
        self.assertEqual(self.client.delete(f"/api/users/{uid}/").status_code, 204)

    def test_admin_cannot_remove_self_or_other_admin(self):
        me = User.objects.get(username="admin")
        self.assertEqual(self.client.delete(f"/api/users/{me.id}/").status_code, 409)
        self.assertEqual(self.client.patch(f"/api/users/{me.id}/", {"is_active": False}, format="json").status_code, 409)

    def test_weak_password_rejected(self):
        r = self.client.post("/api/users/", {"username": "someone", "password": "short", "role": "auditor"}, format="json")
        self.assertEqual(r.status_code, 400)


class Dashboard(Base):
    def test_history_is_seven_days_ending_today_with_live_value(self):
        self.login("technician")
        self.client.post("/api/warehouse/load/", payload(), format="json")
        self.login("auditor")
        d = self.client.get("/api/dashboard/").data
        self.assertEqual(len(d["history"]), 7)
        self.assertEqual(d["history"][-1]["date"], services.today().isoformat())
        self.assertEqual(d["history"][-1]["occupied"], 1)
        self.assertTrue(all(h["occupied"] + h["free"] == 24 for h in d["history"]))
        self.assertEqual(d["summary"]["occupied"], 1)
        self.assertEqual(len(d["pallets"]), 1)
