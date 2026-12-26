import hashlib
import hmac
import json
import socket
import threading
import time
from contextlib import suppress
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from django.core.management import CommandError, call_command
from django.utils import timezone

from app.models import OutboxEvent
from app.services import outbox
from app.services.outbox import publish_next


@pytest.fixture
def receiver(settings):
    """A real HTTP server that records what it gets and answers with `status`."""

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers['Content-Length']))
            self.server.received.append((self.headers['X-Signature'], body))
            self.send_response(self.server.status)
            self.send_header('Location', '/elsewhere')
            self.end_headers()

        def do_GET(self):
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = HTTPServer(('127.0.0.1', 0), Handler)
    server.received, server.status = [], 200
    threading.Thread(target=server.serve_forever, daemon=True).start()
    settings.WEBHOOK_URL = f'http://127.0.0.1:{server.server_port}/hook'
    settings.WEBHOOK_SECRET = 'test-secret'
    yield server
    server.shutdown()
    server.server_close()


@pytest.mark.django_db
def test_event_is_delivered_once_and_signed(api, receiver):
    payment_id = api.sell().json()['payment_id']
    call_command('publish_outbox')
    call_command('publish_outbox')
    [(signature, body)] = receiver.received
    assert signature == 'sha256=' + hmac.new(b'test-secret', body, hashlib.sha256).hexdigest()
    assert json.loads(body)['data']['payment_id'] == payment_id


@pytest.mark.django_db
@pytest.mark.parametrize('status', [500, 302])
def test_failed_delivery_waits_and_tries_again(api, receiver, status):
    # Given a receiver that does not accept the event
    api.sell()
    receiver.status = status
    call_command('publish_outbox')
    event = OutboxEvent.objects.get()
    assert (event.attempts, event.published_at) == (1, None)
    assert event.next_attempt_at > timezone.now()
    # When it recovers and the wait is over
    receiver.status = 200
    OutboxEvent.objects.update(next_attempt_at=timezone.now() - timedelta(seconds=1))
    call_command('publish_outbox')
    # Then the event arrives
    assert OutboxEvent.objects.get().published_at is not None


@pytest.mark.django_db
def test_each_run_tries_an_event_once(api, receiver, monkeypatch):
    # Given a receiver that is down and a wait so short that events are due again at once
    monkeypatch.setattr(outbox, 'MAX_BACKOFF_SECONDS', 0)
    receiver.status = 500
    for _ in range(3):
        api.sell()
    # When the publisher runs, then it ends instead of chasing the same events
    call_command('publish_outbox')
    assert len(receiver.received) == 3


@pytest.mark.django_db
@pytest.mark.parametrize(('attempts', 'wait'), [(0, 2), (1, 4), (4, 32), (50, 3600)])
def test_wait_doubles_up_to_one_hour(attempts, wait):
    def refuse(event):
        raise ConnectionRefusedError

    OutboxEvent.objects.create(type='test', payload={}, attempts=attempts)
    before = timezone.now()
    assert publish_next(refuse, timezone.now()) is False
    waited = (OutboxEvent.objects.get().next_attempt_at - before).total_seconds()
    assert wait <= waited < wait + 1


@pytest.mark.django_db
def test_receiver_that_drips_its_answer_is_abandoned(settings, monkeypatch):
    # Given a receiver that sends a byte at a time, so the socket itself never times out
    monkeypatch.setattr(outbox, 'TIMEOUT_SECONDS', 0.5)
    OutboxEvent.objects.create(type='test', payload={})

    def drip(listener):
        client, _ = listener.accept()
        with client, suppress(OSError):
            client.sendall(b'HTTP/1.1 200 OK\r\n')
            for _ in range(50):
                time.sleep(0.1)
                client.sendall(b'x')

    with socket.create_server(('127.0.0.1', 0)) as listener:
        threading.Thread(target=drip, args=(listener,), daemon=True).start()
        started = time.monotonic()
        # When publishing
        delivered = publish_next(
            outbox.webhook_sender(f'http://127.0.0.1:{listener.getsockname()[1]}', 's'), timezone.now()
        )
    # Then it gives up on time and keeps the event for later
    assert delivered is False
    assert time.monotonic() - started < 2


@pytest.mark.django_db
def test_missing_configuration_is_refused(settings):
    settings.WEBHOOK_URL = 'file:///etc/hostname'
    with pytest.raises(CommandError):
        call_command('publish_outbox')


@pytest.mark.django_db(transaction=True)
def test_publishers_side_by_side_do_not_repeat_events(api, at_once):
    for _ in range(4):
        api.sell()
    everyone_is_sending = threading.Barrier(4, timeout=10)
    sent = []

    def send(event):
        everyone_is_sending.wait()  # all four hold an event at the same moment
        sent.append(event.id)

    assert at_once(lambda _: publish_next(send, timezone.now()), 4) == [True] * 4
    assert len(set(sent)) == 4
