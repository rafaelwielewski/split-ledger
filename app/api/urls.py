from django.urls import path

from app.api.views import BalanceView, PaymentDetailView, PaymentView, PayoutView, QuoteView, RefundView

urlpatterns = [
    path('payments', PaymentView.as_view(), name='payments'),
    path('payments/<uuid:payment_id>', PaymentDetailView.as_view(), name='payment'),
    path('payments/<uuid:payment_id>/refunds', RefundView.as_view(), name='refunds'),
    path('checkout/quote', QuoteView.as_view(), name='quote'),
    path('recipients/<slug:recipient_id>/balance', BalanceView.as_view(), name='balance'),
    path('recipients/<slug:recipient_id>/payouts', PayoutView.as_view(), name='payouts'),
]
