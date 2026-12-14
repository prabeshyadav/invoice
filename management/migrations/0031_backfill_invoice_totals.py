from decimal import ROUND_HALF_UP, Decimal

from django.db import migrations

FIELDS = ['sub_total', 'discount_amount', 'tax_amount', 'total', 'amount_paid', 'balance_due']
BATCH = 500


def money(value):
    return Decimal(value).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def backfill_totals(apps, schema_editor):
    """Store each invoice's totals, worked out as Invoice.compute_totals() did when
    this migration was written (historical models have no custom methods)."""
    Invoice = apps.get_model('management', 'Invoice')
    batch = []
    invoices = Invoice.objects.prefetch_related('tableitems_set', 'payments').iterator(chunk_size=BATCH)
    for invoice in invoices:
        invoice.sub_total = money(sum(
            (money(item.quantity * item.rate) for item in invoice.tableitems_set.all()), Decimal(0)
        ))
        invoice.discount_amount = money(invoice.sub_total * invoice.discount_percent / 100)
        taxable = invoice.sub_total - invoice.discount_amount
        invoice.tax_amount = money(taxable * invoice.tax_percent / 100)
        invoice.total = taxable + invoice.tax_amount
        recorded = money(sum((p.amount for p in invoice.payments.all()), Decimal(0)))
        invoice.amount_paid = max(recorded, invoice.total) if invoice.status == 'paid' else recorded
        invoice.balance_due = max(Decimal('0.00'), invoice.total - invoice.amount_paid)
        batch.append(invoice)
        if len(batch) == BATCH:
            Invoice.objects.bulk_update(batch, FIELDS)
            batch = []
    if batch:
        Invoice.objects.bulk_update(batch, FIELDS)


class Migration(migrations.Migration):

    dependencies = [
        ('management', '0030_invoice_stored_totals'),
    ]

    # Reversing 0030 drops the columns, so there is nothing to undo here.
    operations = [
        migrations.RunPython(backfill_totals, migrations.RunPython.noop),
    ]
