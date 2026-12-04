from django.urls import path

from . import views

app_name = "swiss_krono_vits"

urlpatterns = [
    path("", views.pallet_list, name="pallet_list"),
    path("stock/", views.stock_list, name="stock_list"),
    path("pallets/new/", views.pallet_create, name="pallet_create"),
    path("pallets/<int:pk>/", views.pallet_detail, name="pallet_detail"),
    path("pallets/<int:pk>/edit/", views.pallet_edit, name="pallet_edit"),
    path("pallets/<int:pk>/label/", views.pallet_label, name="pallet_label"),
    path("pallets/<int:pk>/actions/<str:action>/", views.pallet_action, name="pallet_action"),
    path("requests/", views.request_list, name="request_list"),
    path("requests/<int:pk>/<str:action>/", views.request_action, name="request_action"),
    path("history/", views.history, name="history"),
]
