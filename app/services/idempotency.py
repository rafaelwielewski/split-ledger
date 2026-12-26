import hashlib
import json
from collections.abc import Callable

from django.db import transaction

from app.models import IdempotencyRecord
from app.services.errors import IdempotencyConflict


def run_once(key: str, request: dict, action: Callable[[], dict]) -> tuple[dict, bool]:
    """Run `action` once per key and return (response, replayed).

    The key, the effects and the response commit together. A concurrent request with the same key waits on the
    primary key until the first one ends: it then replays the response, or runs if the first one rolled back.
    """
    request_hash = hashlib.sha256(json.dumps(request, sort_keys=True, default=str).encode()).hexdigest()

    with transaction.atomic():
        IdempotencyRecord.objects.bulk_create(
            [IdempotencyRecord(key=key, request_hash=request_hash)], ignore_conflicts=True
        )
        record = IdempotencyRecord.objects.get(key=key)
        if record.request_hash != request_hash:
            raise IdempotencyConflict('Idempotency-Key already used with a different request.')
        if record.response_body is not None:
            return record.response_body, True

        record.response_body = action()
        record.save(update_fields=['response_body'])
        return record.response_body, False
