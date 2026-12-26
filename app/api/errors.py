from django.http import JsonResponse
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

from app.services.errors import BusinessError, IdempotencyConflict, NotFound


def not_found(request, exception):
    return JsonResponse({'detail': 'Not found.'}, status=404)


def exception_handler(error, context):
    if isinstance(error, BusinessError):
        status = 404 if isinstance(error, NotFound) else 409 if isinstance(error, IdempotencyConflict) else 422
        return Response({'detail': str(error)}, status=status)
    return drf_exception_handler(error, context)
