from django.urls import path

from app.api.views import BalanceView, PaymentView, QuoteView

urlpatterns = [
    path('payments', PaymentView.as_view(), name='payments'),
    path('checkout/quote', QuoteView.as_view(), name='quote'),
    path('recipients/<slug:recipient_id>/balance', BalanceView.as_view(), name='balance'),
]
