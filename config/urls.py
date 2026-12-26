from django.urls import include, path

urlpatterns = [
    path('api/v1/', include('app.api.urls')),
]

handler404 = 'app.api.errors.not_found'
