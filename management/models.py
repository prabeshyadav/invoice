from collections.abc import Iterable
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
import uuid

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models, transaction
from invoice import commons
from django.utils.crypto import get_random_string


PERCENT_VALIDATORS = [MinValueValidator(Decimal('0')), MaxValueValidator(Decimal('100'))]


def money(value):
    """Round a Decimal to cents, half up (how invoices are conventionally rounded)."""
    return Decimal(value).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def stored_total() -> models.DecimalField:
    """An invoice total kept up to date by Invoice.save(); never set it by hand."""
    return models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0.00'), editable=False)


# Stored on Invoice so lists, filters and sums run in SQL. compute_totals() is the
# only place they are worked out.
TOTAL_FIELDS = ('sub_total', 'discount_amount', 'tax_amount', 'total', 'amount_paid', 'balance_due')
# Invoice fields that feed them (with the line items and payments): saving any of
# these recalculates the totals.
TOTAL_INPUTS = frozenset({'status', 'discount_percent', 'tax_percent', *TOTAL_FIELDS})


class AddCustomer(models.Model):
    """for handling customer details"""

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='customers')
    customer_type = models.CharField(max_length=255, choices=commons.CUSTOMER_CHOICES, blank=True)
    primary_contact=models.CharField(max_length=255,choices=commons.SALUTATION_CHOICES)
    first_name=models.CharField(max_length=225)
    last_name=models.CharField(max_length=255)
    company_name = models.CharField(max_length=255, blank=True)
    customer_display_name=models.CharField(max_length=255)
    
    
    currency=models.CharField(max_length=255,choices=commons.CURRENCY_CHOICES)
    individual_name = models.CharField(max_length=255, blank=True)
    email = models.EmailField()
    phone = models.CharField(max_length=15)
    website = models.CharField(max_length=255, blank=True)
    mobile=models.CharField(max_length=255)
    #other details part
    
    Portal_Language=models.CharField(max_length=255,choices=commons.LANGUAGE_CHOICES, blank=True)
    
    facebook=models.CharField( max_length=50, blank=True)
    twitter=models.CharField( max_length=50, blank=True)

    
    def fullname(self):
        return f"{self.first_name} {self.last_name}"
    
    def __str__(self):
        return self.fullname()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['owner', 'email'], name='unique_customer_email_per_owner'),
        ]
    
class Invoice(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='invoices')
    customer_name=models.ForeignKey( AddCustomer,on_delete=models.CASCADE, related_name="invoices")
    invoice_number=models.CharField(max_length=25)
    
    invoice_date=models.DateField()
    due_date=models.DateField()
    subject=models.CharField(max_length=255)
    STATUS_CHOICES = (
        ('draft', 'Draft'),
        ('sent', 'Sent'),
        ('paid', 'Paid'),
    )
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='draft', blank=True, null=True)
    discount_percent = models.DecimalField(
        max_digits=5, decimal_places=2, default=Decimal('0'), validators=PERCENT_VALIDATORS
    )
    tax_percent = models.DecimalField(
        max_digits=5, decimal_places=2, default=Decimal('0'), validators=PERCENT_VALIDATORS
    )
    share_token = models.UUIDField(default=uuid.uuid4, editable=False, unique=True)
    notes = models.TextField(blank=True)
    terms = models.TextField(blank=True)
    first_viewed_at = models.DateTimeField(null=True, blank=True)
    view_count = models.PositiveIntegerField(default=0)
    sub_total = stored_total()
    discount_amount = stored_total()
    tax_amount = stored_total()
    total = stored_total()
    amount_paid = stored_total()
    balance_due = stored_total()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['owner', 'invoice_number'], name='unique_invoice_number_per_owner'),
        ]
    # def __str__(self):
    #     return f"Invoice of id {self.id}"
    
    # # def save(self,*args, **kwargs):
    # #     # generate random alphanumeric invoice number 
    # #     # this also handles if the random number is already existed in db
    # #     if not self.invoice_number:
    # #         invoice_number = get_random_string(length=6)
    # #         has_invoice_id = Invoice.objects.filter(invoice_number=invoice_number).exists()
    # #         count = 1
    # #         while has_invoice_id:
    # #             count += 1
    # #             invoice_number = invoice_number + str(count)
    # #             has_invoice_id = Invoice.objects.filter(invoice_number=invoice_number).exists()
    # #         self.invoice_number = invoice_number.upper()
    # #     super().save(*args, **kwargs)
        
    
    @property
    def discounted_total_amount(self):
        """Sub total after discount, before tax (the taxable amount)."""
        return self.sub_total - self.discount_amount

    def recorded_payments(self) -> Decimal:
        if self.pk is None:
            return Decimal('0.00')
        return money(sum((p.amount for p in self.payments.all()), Decimal('0')))

    def compute_totals(self) -> dict[str, Decimal]:
        """The TOTAL_FIELDS values from the line items, payments, discount, tax and status.

        .all() reuses prefetched line items and payments (the recalculate command);
        save() drops those first, so writes always read the rows in the database.
        """
        items = self.tableitems_set.all() if self.pk is not None else []
        sub_total = money(sum((item.amount for item in items), Decimal('0')))
        discount_amount = money(sub_total * self.discount_percent / 100)
        taxable = sub_total - discount_amount
        tax_amount = money(taxable * self.tax_percent / 100)
        total = taxable + tax_amount
        recorded = self.recorded_payments()
        # Marked paid by hand: whatever wasn't recorded was paid outside the app.
        amount_paid = max(recorded, total) if self.status == 'paid' else recorded
        return {
            'sub_total': sub_total,
            'discount_amount': discount_amount,
            'tax_amount': tax_amount,
            'total': total,
            'amount_paid': amount_paid,
            'balance_due': max(Decimal('0.00'), total - amount_paid),
        }

    def save(self, *args, **kwargs):
        update_fields = kwargs.get('update_fields')
        if update_fields is not None and not TOTAL_INPUTS & set(update_fields):
            # Nothing that feeds the totals, such as the share link's view count.
            super().save(*args, **kwargs)
            return
        with transaction.atomic():
            if self.pk is not None:
                # Lock the row so two saves at once (two payments, say) can't store
                # sums read before the other one's rows were written.
                list(Invoice.objects.select_for_update().filter(pk=self.pk).values_list('pk', flat=True))
            cache = getattr(self, '_prefetched_objects_cache', {})
            cache.pop('tableitems_set', None)
            cache.pop('payments', None)
            for name, value in self.compute_totals().items():
                setattr(self, name, value)
            if update_fields is not None:
                kwargs['update_fields'] = {*update_fields, *TOTAL_FIELDS}
            super().save(*args, **kwargs)

    def replace_line_items(self, items: Iterable[dict]) -> None:
        """Swap the line items for these (TableItems field values) in one insert, then
        store the new totals."""
        self.tableitems_set.all().delete()
        TableItems.objects.bulk_create(TableItems(invoice=self, **item) for item in items)
        self.recalculate_totals()

    def recalculate_totals(self) -> None:
        """Store fresh totals. Line item and payment saves and deletes call this; call it
        yourself after bulk writes (bulk_create, QuerySet.update or .delete)."""
        self.save(update_fields=TOTAL_FIELDS)

    def reopen_if_underpaid(self):
        """Paid -> sent once a payment is lowered, moved or deleted and the recorded
        payments no longer cover the total."""
        if self.status == 'paid' and self.recorded_payments() < self.total:
            self.status = 'sent'
            self.save(update_fields=['status'])


def recalculate_invoice_totals(*invoice_ids: int | None) -> None:
    """recalculate_totals() for each of these invoices (None, a line item without one, is skipped)."""
    for invoice in Invoice.objects.filter(pk__in=[pk for pk in invoice_ids if pk is not None]):
        invoice.recalculate_totals()


class Items(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='catalog_items')
    type=models.CharField( max_length=50,choices=commons.ITEM_CHOICES,blank=True)
    name=models.CharField( max_length=50)
    description=models.TextField()
    selling_price = models.DecimalField(max_digits=12, decimal_places=2)
    tax_rate = models.DecimalField(max_digits=5, decimal_places=2, validators=PERCENT_VALIDATORS)
    unit=models.CharField(max_length=255)

class TableItems(models.Model):
    items_details=models.CharField(max_length=225)
    quantity = models.DecimalField(max_digits=10, decimal_places=2)
    rate = models.DecimalField(max_digits=12, decimal_places=2)
    invoice=models.ForeignKey(Invoice,on_delete=models.CASCADE, null=True)
    
    
    @property
    def amount(self):
        return money(self.quantity * self.rate)

    def save(self, *args, **kwargs):
        moved_from = None if self._state.adding else (
            TableItems.objects.filter(pk=self.pk).values_list('invoice_id', flat=True).first()
        )
        super().save(*args, **kwargs)
        # self.invoice is the caller's own Invoice object when it has one, so it sees
        # the new totals too.
        invoice = self.invoice
        if invoice is not None:
            invoice.recalculate_totals()
        if moved_from != self.invoice_id:
            recalculate_invoice_totals(moved_from)

    def delete(self, *args, **kwargs):
        invoice = self.invoice
        result = super().delete(*args, **kwargs)
        if invoice is not None:
            invoice.recalculate_totals()
        return result


class OrganizationProfile(models.Model):
    """Business branding, tax ID and bank details per owner, used on invoices and PDFs."""
    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='organization_profile')
    company_name = models.CharField(max_length=255, default='InvoicePro', blank=True)
    tax_id = models.CharField(max_length=50, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=50, blank=True)
    address = models.TextField(blank=True)
    website = models.CharField(max_length=255, blank=True)
    bank_details = models.TextField(blank=True)
    invoice_notes = models.TextField(blank=True)

    def __str__(self):
        return f"{self.company_name or 'Profile'} ({self.owner.username})"


class Payment(models.Model):
    PAYMENT_METHOD_CHOICES = (
        ('bank_transfer', 'Bank Transfer'),
        ('cash', 'Cash'),
        ('card', 'Credit/Debit Card'),
        ('cheque', 'Cheque'),
        ('digital_wallet', 'Digital Wallet (eSewa / Khalti)'),
        ('other', 'Other'),
    )

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='payments')
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name='payments')
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    payment_date = models.DateField(default=date.today)
    payment_method = models.CharField(max_length=30, choices=PAYMENT_METHOD_CHOICES, default='bank_transfer')
    reference = models.CharField(max_length=100, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-payment_date', '-created_at']

    def __str__(self):
        return f"Payment of {self.amount} for {self.invoice.invoice_number}"

    def save(self, *args, **kwargs):
        is_new = self._state.adding
        previous = None if is_new else Payment.objects.filter(pk=self.pk).values('invoice_id', 'amount').first()
        super().save(*args, **kwargs)
        invoice = self.invoice
        invoice.recalculate_totals()
        if invoice.balance_due <= Decimal('0.00') and invoice.status != 'paid':
            invoice.status = 'paid'
            invoice.save(update_fields=['status'])
        if previous and previous['invoice_id'] != self.invoice_id:
            moved_from = Invoice.objects.get(pk=previous['invoice_id'])
            moved_from.recalculate_totals()
            moved_from.reopen_if_underpaid()
        elif previous and self.amount < previous['amount']:
            invoice.reopen_if_underpaid()
        if is_new:
            method = self.get_payment_method_display()
            ref_str = f" (Ref: {self.reference})" if self.reference else ""
            InvoiceActivity.objects.create(
                invoice=invoice,
                activity_type='payment',
                message=f"Payment of {self.amount} recorded via {method}{ref_str}",
            )

    def delete(self, *args, **kwargs):
        invoice = self.invoice
        amount = self.amount
        super().delete(*args, **kwargs)
        invoice.recalculate_totals()
        invoice.reopen_if_underpaid()
        InvoiceActivity.objects.create(
            invoice=invoice,
            activity_type='payment_deleted',
            message=f"Payment of {amount} deleted",
        )


class InvoiceActivity(models.Model):
    ACTIVITY_CHOICES = (
        ('created', 'Created'),
        ('updated', 'Updated'),
        ('sent', 'Sent'),
        ('viewed', 'Viewed'),
        ('payment', 'Payment Recorded'),
        ('payment_deleted', 'Payment Deleted'),
        ('reminder', 'Reminder Sent'),
        ('status', 'Status Changed'),
    )

    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name='activities')
    activity_type = models.CharField(max_length=20, choices=ACTIVITY_CHOICES)
    message = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.activity_type} - {self.invoice.invoice_number} ({self.created_at})"




    
