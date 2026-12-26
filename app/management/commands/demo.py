import uuid
from concurrent.futures import ThreadPoolExecutor

from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.db.models import Sum
from rest_framework.test import APIClient

from app.models import LedgerEntry


def post(path: str, data: dict):
    client = APIClient(headers={'Idempotency-Key': str(uuid.uuid4()), 'Host': 'localhost'})
    return client.post(f'/api/v1/{path}', data, format='json')


class Command(BaseCommand):
    help = 'Tell the whole story through the HTTP API: sale, payout, refund, debt, recovery and a race.'

    def handle(self, *args, **options):
        run = uuid.uuid4().hex[:6]  # fresh recipients, so the demo can run again on the same database
        self.bakery, self.courier = f'bakery-{run}', f'courier-{run}'

        self.stdout.write('1. A customer pays 100.00 by card')
        payment = self.sell()
        self.stdout.write(f'   platform fee {payment["platform_fee_amount"]}')
        self.balances()

        self.stdout.write('\n2. The bakery withdraws everything')
        self.expect(201, post(f'recipients/{self.bakery}/payouts', {'amount': payment['receivables'][0]['amount']}))
        self.balances()

        self.stdout.write('\n3. The customer returns part of the order: 33.33')
        refund = self.expect(201, post(f'payments/{payment["payment_id"]}/refunds', {'amount': '33.33'}))
        parts = [refund['fee_returned'], *(part['amount'] for part in refund['taken_from'])]
        self.stdout.write(f'   {" + ".join(parts)} = 33.33 (platform, bakery, courier)')
        self.balances()

        self.stdout.write('\n4. The bakery now owes money, so a withdrawal is refused')
        refused = self.expect(422, post(f'recipients/{self.bakery}/payouts', {'amount': '10.00'}))
        self.stdout.write(f'   422 {refused["detail"]}')

        self.stdout.write('\n5. The next sale pays the debt first')
        payment = self.sell()
        self.balances()

        self.stdout.write('\n6. Twenty refunds of 30.00 hit that 100.00 sale at the same time')
        with ThreadPoolExecutor(20) as pool:
            statuses = list(pool.map(lambda _: self.refund_in_thread(payment['payment_id']), range(20)))
        accepted = statuses.count(201)
        self.stdout.write(f'   {accepted} accepted, {statuses.count(422)} refused')
        self.balances()

        operations = LedgerEntry.objects.values('operation_id').annotate(total=Sum('amount'))
        broken = operations.exclude(total=0).count()
        self.stdout.write(f'\nLedger: {operations.count()} operations, {broken} that do not sum to zero')
        if accepted != 3 or broken:
            raise CommandError('The demo found an inconsistency.')

    def sell(self) -> dict:
        splits = [
            {'recipient_id': self.bakery, 'role': 'seller', 'percent': 80},
            {'recipient_id': self.courier, 'role': 'delivery', 'percent': 20},
        ]
        data = {'amount': '100.00', 'currency': 'BRL', 'payment_method': 'card', 'splits': splits}
        return self.expect(201, post('payments', data))

    def balances(self) -> None:
        for name, recipient_id in (('bakery', self.bakery), ('courier', self.courier)):
            response = APIClient(headers={'Host': 'localhost'}).get(f'/api/v1/recipients/{recipient_id}/balance')
            self.stdout.write(f'   {name:<8}{self.expect(200, response)["balance"]:>8}')

    @staticmethod
    def refund_in_thread(payment_id: str) -> int:
        try:
            return post(f'payments/{payment_id}/refunds', {'amount': '30.00'}).status_code
        finally:
            connection.close()

    @staticmethod
    def expect(status: int, response) -> dict:
        if response.status_code != status:
            raise CommandError(f'Expected {status}, got {response.status_code}: {response.content.decode()}')
        return response.json()
