import hashlib
import hmac
import http.client
import json
import socket
import threading
from collections.abc import Callable
from contextlib import closing, contextmanager, suppress
from datetime import datetime, timedelta
from urllib.parse import urlsplit

from django.db import transaction
from django.utils import timezone

from app.models import OutboxEvent

TIMEOUT_SECONDS = 5
MAX_BACKOFF_SECONDS = 3600


def publish_next(send: Callable[[OutboxEvent], None], due_by: datetime) -> bool | None:
    """Publish one event due by then. Returns None when there is none, otherwise whether it was delivered.

    `skip_locked` lets several publishers run side by side. If the process dies after sending and before the
    commit, the event goes out again: delivery is at least once, and receivers deduplicate by event id.
    """
    with transaction.atomic():
        event = (
            OutboxEvent.objects.select_for_update(skip_locked=True)
            .filter(published_at__isnull=True, next_attempt_at__lte=due_by)
            .order_by('next_attempt_at')
            .first()
        )
        if event is None:
            return None

        event.attempts += 1
        try:
            send(event)
        except (OSError, http.client.HTTPException):  # refused, timed out, broken or error answer
            backoff = min(2 ** min(event.attempts, 12), MAX_BACKOFF_SECONDS)
            event.next_attempt_at = timezone.now() + timedelta(seconds=backoff)
        else:
            event.published_at = timezone.now()
        event.save(update_fields=['attempts', 'next_attempt_at', 'published_at'])
        return event.published_at is not None


def webhook_sender(url: str, secret: str) -> Callable[[OutboxEvent], None]:
    target = urlsplit(url)
    connection_class = http.client.HTTPSConnection if target.scheme == 'https' else http.client.HTTPConnection
    path = (target.path or '/') + (f'?{target.query}' if target.query else '')

    def send(event: OutboxEvent) -> None:
        body = json.dumps({'id': str(event.id), 'type': event.type, 'data': event.payload}).encode()
        signature = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        headers = {'Content-Type': 'application/json', 'X-Signature': f'sha256={signature}'}

        connection = connection_class(target.hostname, target.port, timeout=TIMEOUT_SECONDS)
        with closing(connection):
            connection.connect()
            with _deadline(connection.sock):
                connection.request('POST', path, body, headers)
                status = connection.getresponse().status
        if not 200 <= status < 300:
            raise OSError(f'Receiver answered {status}')

    return send


@contextmanager
def _deadline(sock: socket.socket):
    """The socket timeout restarts at every byte, so a receiver that drips its answer could hold us forever."""
    expired = threading.Event()

    def abort():
        expired.set()
        with suppress(OSError):  # the request may have just finished
            sock.shutdown(socket.SHUT_RDWR)

    timer = threading.Timer(TIMEOUT_SECONDS, abort)
    timer.start()
    try:
        yield
    finally:
        timer.cancel()
    if expired.is_set():
        raise TimeoutError('Receiver took too long')
