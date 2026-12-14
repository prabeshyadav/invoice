"""REST API (JWT) under /api/. Every queryset is scoped to request.user."""

import csv
import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from django.db import transaction
from django.db.models import Count, F, Q, QuerySet, Sum, Value
from django.db.models.functions import Coalesce
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.generics import CreateAPIView
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.routers import DefaultRouter

from .models import AddCustomer, Invoice, InvoiceActivity, Items, OrganizationProfile, Payment, TableItems, money
from .serializers import (
    AddCustomerSerializer,
    InvoiceSerializer,
    InvoiceSummarySerializer,
    ItemsSerializer,
    OrganizationProfileSerializer,
    PaymentSerializer,
    PublicInvoiceSerializer,
    RegisterSerializer,
    SendEmailSerializer,
    TableItemsSerializer,
    _duplicate_number_as_400,
)
from .pdf import render_to_pdf
from .tasks import send_due_date_email, send_invoice_email
from .utils import new_invoice_number


def id_param(request, name):
    """A numeric ?<name>= filter value, or None. Anything else is a 400, not a 500."""
    value = request.query_params.get(name)
    if value and not value.isdigit():
        raise ValidationError({name: 'Must be a numeric id.'})
    return value


def uuid_or_none(value):
    """Filtering a UUIDField by a malformed string raises (a 500); None matches nothing."""
    try:
        return uuid.UUID(str(value))
    except ValueError:
        return None


class RegisterView(CreateAPIView):
    permission_classes = [permissions.AllowAny]
    serializer_class = RegisterSerializer


class OwnedViewSetMixin:
    """Scope every query to request.user and stamp new rows with it.

    Objects owned by someone else are simply not in the queryset, so detail
    routes return 404 for them rather than revealing that they exist.
    """
    owner_lookup = 'owner'

    def get_queryset(self):
        return super().get_queryset().filter(**{self.owner_lookup: self.request.user})

    def perform_create(self, serializer):
        serializer.save(owner=self.request.user)


class AddCustomerViewSet(OwnedViewSetMixin, viewsets.ModelViewSet):
    queryset = AddCustomer.objects.all().order_by('-id')
    serializer_class = AddCustomerSerializer

    @action(detail=False, methods=['get'])
    def export_csv(self, request):
        customers = self.get_queryset()
        response = HttpResponse(content_type='text/csv')
        response['Content-Disposition'] = 'attachment; filename="customers.csv"'
        writer = csv.writer(response)
        writer.writerow([
            'Display Name', 'First Name', 'Last Name', 'Company', 'Type',
            'Email', 'Phone', 'Mobile', 'Currency', 'Website',
        ])
        for c in customers:
            writer.writerow([
                c.customer_display_name,
                c.first_name,
                c.last_name,
                c.company_name,
                c.customer_type,
                c.email,
                c.phone,
                c.mobile,
                c.currency,
                c.website,
            ])
        return response


class InvoiceViewSet(OwnedViewSetMixin, viewsets.ModelViewSet):
    # Totals are stored on the invoice, so lists load no line items or payments.
    queryset = Invoice.objects.select_related('customer_name').order_by('-id')
    serializer_class = InvoiceSerializer
    # Declared so the email actions can set it; None means no scoped limit.
    throttle_scope = None

    def get_serializer_class(self) -> type[InvoiceSerializer] | type[InvoiceSummarySerializer]:
        return InvoiceSummarySerializer if self.action == 'list' else InvoiceSerializer

    def get_queryset(self) -> QuerySet[Invoice]:
        queryset = super().get_queryset()
        customer_id = id_param(self.request, 'customer')
        if customer_id:
            queryset = queryset.filter(customer_name_id=customer_id)
        if self.action == 'retrieve':
            # Only the single invoice page shows line items, payments and the
            # activity log (which grows with every view of the share link).
            queryset = queryset.prefetch_related('tableitems_set', 'payments', 'activities')
        return queryset

    def filter_queryset(self, queryset: QuerySet) -> QuerySet:
        """The list's ?search= (number, subject, customer) and ?status= (a display status)."""
        queryset = super().filter_queryset(queryset)
        if self.action != 'list':
            return queryset
        search = self.request.query_params.get('search', '').strip()
        if search:
            queryset = queryset.filter(
                Q(invoice_number__icontains=search)
                | Q(subject__icontains=search)
                | Q(customer_name__customer_display_name__icontains=search)
            )
        wanted = self.request.query_params.get('status')
        if wanted:
            if wanted not in DISPLAY_STATUSES:
                raise ValidationError({'status': f'Must be one of: {", ".join(DISPLAY_STATUSES)}.'})
            queryset = queryset.filter(display_status_conditions(timezone.localdate())[wanted])
        return queryset

    @action(detail=False, methods=['get'])
    def status_counts(self, request: Request) -> Response:
        """Invoice count per display status (the list's filter tabs), plus `all`."""
        conditions = display_status_conditions(timezone.localdate())
        counts = {name: Count('pk', filter=condition) for name, condition in conditions.items()}
        return Response(self.get_queryset().aggregate(all=Count('pk'), **counts))

    def _pdf_context(self, invoice):
        profile, _ = OrganizationProfile.objects.get_or_create(
            owner=invoice.owner,
            defaults={'company_name': 'InvoicePro', 'email': invoice.owner.email}
        )
        return {
            'invoice_object': invoice,
            'invoice_items': invoice.tableitems_set.all(),
            'organization': profile,
        }

    @action(detail=True, methods=['post'])
    def duplicate(self, request, pk=None):
        source = self.get_object()
        today = timezone.localdate()
        days_delta = (source.due_date - source.invoice_date).days if source.due_date >= source.invoice_date else 30
        with _duplicate_number_as_400():
            new_inv = Invoice.objects.create(
                owner=request.user,
                customer_name=source.customer_name,
                invoice_number=new_invoice_number(request.user),
                invoice_date=today,
                due_date=today + timedelta(days=days_delta),
                subject=f"{source.subject} (Copy)",
                status='draft',
                discount_percent=source.discount_percent,
                tax_percent=source.tax_percent,
                notes=source.notes,
                terms=source.terms,
            )
            new_inv.replace_line_items(
                {'items_details': item.items_details, 'quantity': item.quantity, 'rate': item.rate}
                for item in source.tableitems_set.all()
            )
            InvoiceActivity.objects.create(
                invoice=new_inv,
                activity_type='created',
                message=f'Invoice {new_inv.invoice_number} created (duplicated from {source.invoice_number})',
            )
        return Response(InvoiceSerializer(new_inv).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['get'])
    def pdf(self, request, pk=None):
        invoice = self.get_object()
        response = render_to_pdf('invoice_pdf.html', self._pdf_context(invoice))
        if response is None:
            return Response({'detail': 'Could not generate PDF.'}, status=500)
        response['Content-Disposition'] = (
            f'attachment; filename="invoice-{invoice.invoice_number}.pdf"'
        )
        return response

    @action(detail=True, methods=['post'], throttle_scope='email')
    def send_email(self, request, pk=None):
        invoice = self.get_object()
        params = SendEmailSerializer(data=request.data)
        params.is_valid(raise_exception=True)
        to_email = params.validated_data.get('to') or invoice.customer_name.email
        subject = params.validated_data.get('subject') or f'Invoice {invoice.invoice_number}'
        message = params.validated_data.get('message') or (
            f'Please find attached invoice {invoice.invoice_number} '
            f'due on {invoice.due_date}.'
        )
        if invoice.status == 'draft':
            invoice.status = 'sent'
            invoice.save(update_fields=['status'])
        InvoiceActivity.objects.create(
            invoice=invoice,
            activity_type='sent',
            message=f'Invoice emailed to {to_email}',
        )
        # PDF rendering and SMTP are slow; the worker does them.
        send_invoice_email.delay(invoice.id, to_email, subject, message)
        return Response(
            {'detail': f'Sending invoice to {to_email}…'}, status=status.HTTP_202_ACCEPTED
        )

    @action(detail=True, methods=['post'], throttle_scope='email')
    def send_reminder(self, request, pk=None):
        invoice = self.get_object()
        if invoice.status == 'paid' or invoice.balance_due <= Decimal('0.00'):
            return Response({'detail': 'Invoice is already paid.'}, status=status.HTTP_400_BAD_REQUEST)
        to_email = invoice.customer_name.email
        if not to_email:
            return Response({'detail': 'Customer has no email address.'}, status=status.HTTP_400_BAD_REQUEST)
        send_due_date_email.delay(invoice.id)
        InvoiceActivity.objects.create(
            invoice=invoice,
            activity_type='reminder',
            message=f'Payment reminder emailed to {to_email}',
        )
        return Response({'detail': f'Payment reminder sent to {to_email}.'}, status=status.HTTP_200_OK)

    @action(detail=False, methods=['get'])
    def export_csv(self, request):
        invoices = self.get_queryset()
        response = HttpResponse(content_type='text/csv')
        response['Content-Disposition'] = 'attachment; filename="invoices.csv"'
        writer = csv.writer(response)
        writer.writerow([
            'Invoice Number', 'Customer', 'Invoice Date', 'Due Date',
            'Subject', 'Status', 'Subtotal', 'Discount Amount', 'Tax Amount',
            'Total', 'Amount Paid', 'Balance Due',
        ])
        for inv in invoices:
            writer.writerow([
                inv.invoice_number,
                inv.customer_name.customer_display_name,
                inv.invoice_date,
                inv.due_date,
                inv.subject,
                inv.status,
                inv.sub_total,
                inv.discount_amount,
                inv.tax_amount,
                inv.total,
                inv.amount_paid,
                inv.balance_due,
            ])
        return response


class TableItemsViewSet(OwnedViewSetMixin, viewsets.ModelViewSet):
    queryset = TableItems.objects.select_related('invoice').order_by('-id')
    serializer_class = TableItemsSerializer
    owner_lookup = 'invoice__owner'

    def perform_create(self, serializer):
        # Ownership comes from the invoice, which the serializer restricts to request.user.
        serializer.save()

    def get_queryset(self):
        queryset = super().get_queryset()
        invoice_id = id_param(self.request, 'invoice')
        if invoice_id:
            queryset = queryset.filter(invoice_id=invoice_id)
        return queryset


class ItemsViewSet(OwnedViewSetMixin, viewsets.ModelViewSet):
    queryset = Items.objects.all().order_by('-id')
    serializer_class = ItemsSerializer


def display_status(invoice, today):
    """Mirror of the frontend's displayStatus (frontend/lib/api.ts): paid, then
    overdue (unpaid and due before today), then partially paid."""
    amount_paid = invoice.amount_paid
    if invoice.status == 'paid' or (invoice.balance_due <= 0 and amount_paid > 0):
        return 'paid'
    if invoice.due_date < today:
        return 'overdue'
    if amount_paid > 0:
        return 'partially_paid'
    return invoice.status or 'draft'


DISPLAY_STATUSES = ('draft', 'sent', 'partially_paid', 'paid', 'overdue')


def display_status_conditions(today: date) -> dict[str, Q]:
    """display_status as one filter per status, on the stored totals, step by step."""
    paid = Q(status='paid') | Q(balance_due__lte=0, amount_paid__gt=0)
    not_due = Q(due_date__gte=today)
    nothing_paid = Q(amount_paid=0)
    return {
        'paid': paid,
        'overdue': ~paid & Q(due_date__lt=today),
        'partially_paid': ~paid & not_due & Q(amount_paid__gt=0),
        'draft': (Q(status='draft') | Q(status='') | Q(status__isnull=True)) & not_due & nothing_paid,
        'sent': Q(status='sent') & not_due & nothing_paid,
    }


def last_months(today: date, count: int) -> list[tuple[date, date]]:
    """(first day, first day of the next month) for this month and the count - 1
    before it, oldest first."""
    starts = [today.replace(day=1)]
    while len(starts) < count:
        starts.insert(0, (starts[0] - timedelta(days=1)).replace(day=1))
    return [(start, (start + timedelta(days=32)).replace(day=1)) for start in starts]


class DashboardViewSet(viewsets.ViewSet):
    """GET /api/dashboard/: the owner's billing summary in one response.

    The database adds up the stored invoice totals, so the figures match the invoice
    pages to the cent and only the listed invoices are loaded. Five queries whatever
    the invoice count: customers, invoice sums, payment sums, recent, upcoming.
    """

    STATUS_ORDER = ('paid', 'sent', 'partially_paid', 'draft', 'overdue')

    def list(self, request: Request) -> Response:
        today = timezone.localdate()
        invoices = Invoice.objects.filter(owner=request.user)
        conditions = display_status_conditions(today)
        months = last_months(today, 6)
        zero = Decimal('0')

        def in_month(field: str, start: date, end: date) -> Q:
            return Q(**{f'{field}__gte': start, f'{field}__lt': end})

        sums = invoices.aggregate(
            invoice_count=Count('pk'),
            billed=Sum('total', default=zero),
            collected=Sum('amount_paid', default=zero),
            outstanding=Sum('balance_due', default=zero),
            overdue=Sum('balance_due', filter=conditions['overdue'], default=zero),
            **{f'status_count_{s}': Count('pk', filter=conditions[s]) for s in self.STATUS_ORDER},
            **{f'status_total_{s}': Sum('total', filter=conditions[s], default=zero) for s in self.STATUS_ORDER},
            **{f'billed_{i}': Sum('total', filter=in_month('invoice_date', *month), default=zero)
               for i, month in enumerate(months)},
            # Invoices marked paid by hand count in the month they were issued, for
            # whatever of their amount_paid wasn't recorded as payments.
            **{f'paid_{i}': Sum('amount_paid', filter=Q(status='paid') & in_month('invoice_date', *month), default=zero)
               for i, month in enumerate(months)},
        )
        payments = Payment.objects.filter(invoice__owner=request.user).aggregate(
            **{f'received_{i}': Sum('amount', filter=in_month('payment_date', *month), default=zero)
               for i, month in enumerate(months)},
            **{f'recorded_{i}': Sum(
                'amount', filter=Q(invoice__status='paid') & in_month('invoice__invoice_date', *month), default=zero
            ) for i, month in enumerate(months)},
        )
        listed = invoices.select_related('customer_name')
        recent = listed.order_by('-id')[:6]
        upcoming = listed.filter(~(conditions['paid'] | conditions['overdue'])).order_by('due_date', 'id')[:5]

        fmt = lambda value: f'{money(value):.2f}'  # noqa: E731
        return Response({
            'invoice_count': sums['invoice_count'],
            'customer_count': AddCustomer.objects.filter(owner=request.user).count(),
            'totals': {name: fmt(sums[name]) for name in ('billed', 'collected', 'outstanding', 'overdue')},
            'by_status': {
                s: {'count': sums[f'status_count_{s}'], 'amount': fmt(sums[f'status_total_{s}'])} for s in self.STATUS_ORDER
            },
            'monthly_trend': [
                {
                    'month': start.strftime('%b'),
                    'year': start.year,
                    'billed': fmt(sums[f'billed_{i}']),
                    'collected': fmt(payments[f'received_{i}'] + sums[f'paid_{i}'] - payments[f'recorded_{i}']),
                }
                for i, (start, _) in enumerate(months)
            ],
            'recent': InvoiceSummarySerializer(recent, many=True).data,
            'upcoming': InvoiceSummarySerializer(upcoming, many=True).data,
        })


class PaymentViewSet(OwnedViewSetMixin, viewsets.ModelViewSet):
    """CRUD /api/payments/: Record and track payments on invoices."""
    queryset = Payment.objects.select_related('invoice').order_by('-payment_date', '-id')
    serializer_class = PaymentSerializer

    def get_queryset(self):
        queryset = super().get_queryset()
        invoice_id = id_param(self.request, 'invoice')
        if invoice_id:
            queryset = queryset.filter(invoice_id=invoice_id)
        return queryset

    # PaymentSerializer.validate locks the invoice; the lock must last until the payment is saved.
    @transaction.atomic
    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().create(request, *args, **kwargs)

    @transaction.atomic
    def update(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().update(request, *args, **kwargs)


class OrganizationViewSet(viewsets.ViewSet):
    """GET and POST/PUT /api/organization/: Business profile & branding for invoices."""
    permission_classes = [permissions.IsAuthenticated]

    def list(self, request):
        profile, _ = OrganizationProfile.objects.get_or_create(
            owner=request.user,
            defaults={'company_name': 'InvoicePro', 'email': request.user.email}
        )
        return Response(OrganizationProfileSerializer(profile).data)

    def create(self, request):
        profile, _ = OrganizationProfile.objects.get_or_create(
            owner=request.user,
            defaults={'company_name': 'InvoicePro', 'email': request.user.email}
        )
        serializer = OrganizationProfileSerializer(profile, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class PublicInvoiceViewSet(viewsets.ViewSet):
    """Public read-only invoice view for clients via share_token (no auth required)."""
    permission_classes = [permissions.AllowAny]

    def retrieve(self, request, pk=None):
        invoice = (
            Invoice.objects.filter(share_token=uuid_or_none(pk))
            .select_related('customer_name', 'owner')
            .prefetch_related('tableitems_set')
            .first()
        )
        if not invoice:
            return Response({'detail': 'Invoice not found.'}, status=status.HTTP_404_NOT_FOUND)

        now = timezone.now()
        # Counted in the database, so views at the same moment aren't lost.
        Invoice.objects.filter(pk=invoice.pk).update(
            view_count=F('view_count') + 1,
            first_viewed_at=Coalesce('first_viewed_at', Value(now)),
        )

        recent_view = invoice.activities.filter(activity_type='viewed').order_by('-created_at').first()
        if not recent_view or (now - recent_view.created_at).total_seconds() > 1800:
            InvoiceActivity.objects.create(
                invoice=invoice,
                activity_type='viewed',
                message='Customer viewed invoice online',
            )

        return Response(PublicInvoiceSerializer(invoice).data)

    @action(detail=True, methods=['get'])
    def pdf(self, request, pk=None):
        invoice = (
            Invoice.objects.filter(share_token=uuid_or_none(pk))
            .select_related('customer_name', 'owner')
            .prefetch_related('tableitems_set')
            .first()
        )
        if not invoice:
            return Response({'detail': 'Invoice not found.'}, status=status.HTTP_404_NOT_FOUND)
        profile, _ = OrganizationProfile.objects.get_or_create(
            owner=invoice.owner,
            defaults={'company_name': 'InvoicePro', 'email': invoice.owner.email}
        )
        context = {
            'invoice_object': invoice,
            'invoice_items': invoice.tableitems_set.all(),
            'organization': profile,
        }
        response = render_to_pdf('invoice_pdf.html', context)
        if response is None:
            return Response({'detail': 'Could not generate PDF.'}, status=500)
        response['Content-Disposition'] = f'attachment; filename="invoice-{invoice.invoice_number}.pdf"'
        return response


router = DefaultRouter()
router.register('dashboard', DashboardViewSet, basename='api-dashboard')
router.register('customers', AddCustomerViewSet, basename='api-customers')
router.register('invoices', InvoiceViewSet, basename='api-invoices')
router.register('line-items', TableItemsViewSet, basename='api-line-items')
router.register('items', ItemsViewSet, basename='api-items')
router.register('payments', PaymentViewSet, basename='api-payments')
router.register('organization', OrganizationViewSet, basename='api-organization')
router.register('public-invoices', PublicInvoiceViewSet, basename='api-public-invoices')
