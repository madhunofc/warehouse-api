from django.urls import path

from . import views

urlpatterns = [
    path("auth/login/", views.LoginView.as_view()),
    path("auth/logout/", views.LogoutView.as_view()),
    path("auth/me/", views.MeView.as_view()),
    path("warehouse/map/", views.MapView.as_view()),
    path("warehouse/load/", views.LoadView.as_view()),
    path("warehouse/locations/<str:code>/unload/", views.UnloadView.as_view()),
    path("shuttle/", views.ShuttleView.as_view()),
    path("dashboard/", views.DashboardView.as_view()),
    path("users/", views.UserListView.as_view()),
    path("users/<int:pk>/", views.UserDetailView.as_view()),
]
