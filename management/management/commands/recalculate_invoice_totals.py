from django.core.management.base import BaseCommand, CommandError

from management.models import TOTAL_FIELDS, Invoice


class Command(BaseCommand):
    help = (
        'Recalculate the stored invoice totals, for invoices changed by bulk writes that '
        'skipped Invoice.save(). With --check, only report the ones that are out of date.'
    )

    def add_arguments(self, parser):
        parser.add_argument('--check', action='store_true', help='Report out-of-date totals and exit 1; change nothing.')

    def handle(self, *args, check: bool = False, **options) -> None:
        stale = []
        invoices = Invoice.objects.prefetch_related('tableitems_set', 'payments').iterator(chunk_size=500)
        for invoice in invoices:
            if {name: getattr(invoice, name) for name in TOTAL_FIELDS} != invoice.compute_totals():
                stale.append(invoice.invoice_number)
                if not check:
                    invoice.recalculate_totals()
        if check and stale:
            raise CommandError(f'{len(stale)} invoice(s) have out-of-date totals: {", ".join(stale[:20])}')
        verb = 'are out of date' if check else 'were recalculated'
        self.stdout.write(f'{len(stale)} invoice(s) {verb}.')
