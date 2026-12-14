"use client";

import { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { RequireAuth } from "@/lib/auth";
import {
  apiErrorMessage,
  apiFetch,
  customerName,
  displayStatus,
  formatDate,
  formatMoney,
  listAll,
  type Customer,
  type InvoiceSummary,
} from "@/lib/api";
import CustomerForm, { type CustomerPayload } from "@/components/CustomerForm";
import ConfirmModal from "@/components/ConfirmModal";
import Icon from "@/components/Icon";
import { PieChart, type ChartSegment } from "@/components/Charts";
import { useToast } from "@/lib/toast";
import {
  Avatar,
  Card,
  EmptyState,
  ErrorBanner,
  PageHeader,
  Spinner,
  StatusBadge,
  btnDanger,
  btnPrimary,
  btnSecondary,
  card,
  td,
  th,
  trLink,
} from "@/components/ui";

export default function CustomerDetailPage() {
  return (
    <RequireAuth>
      <Suspense fallback={<Spinner />}>
        <CustomerDetailBody />
      </Suspense>
    </RequireAuth>
  );
}

function InfoRow({ icon, label, children }: { icon: string; label: string; children: React.ReactNode }) {
  return (
    <div className="flex gap-3 py-2.5">
      <Icon name={icon} className="mt-0.5 text-[18px] text-faint" />
      <div className="min-w-0">
        <dt className="text-xs text-muted">{label}</dt>
        <dd className="break-words text-sm text-ink">{children || "—"}</dd>
      </div>
    </div>
  );
}

function CustomerDetailBody() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const toast = useToast();
  const [customer, setCustomer] = useState<Customer | null>(null);
  const [invoices, setInvoices] = useState<InvoiceSummary[]>([]);
  const [editing, setEditing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [showDeleteModal, setShowDeleteModal] = useState(false);

  useEffect(() => {
    Promise.all([apiFetch<Customer>(`/customers/${id}/`), listAll<InvoiceSummary>(`/invoices/?customer=${id}`)])
      .then(([c, inv]) => {
        setCustomer(c);
        setInvoices(inv);
      })
      .catch((e) => setError(apiErrorMessage(e)))
      .finally(() => setLoading(false));
  }, [id]);

  async function onSave(payload: CustomerPayload) {
    setError(null);
    setBusy(true);
    try {
      setCustomer(await apiFetch<Customer>(`/customers/${id}/`, { method: "PATCH", body: JSON.stringify(payload) }));
      setEditing(false);
      toast.success("Customer updated successfully.");
    } catch (e) {
      const msg = apiErrorMessage(e);
      setError(msg);
      toast.error(msg);
    } finally {
      setBusy(false);
    }
  }

  async function onDelete() {
    setBusy(true);
    try {
      await apiFetch(`/customers/${id}/`, { method: "DELETE" });
      toast.success("Customer deleted.");
      router.replace("/customers");
    } catch (e) {
      const msg = apiErrorMessage(e);
      setError(msg);
      toast.error(msg);
      setBusy(false);
    }
  }

  if (loading) return <Spinner />;
  if (!customer) return <ErrorBanner message={error ?? "Customer not found."} />;

  const name = customerName(customer);
  const total = invoices.reduce((s, i) => s + Number(i.total), 0);
  const outstanding = invoices.reduce(
    (s, i) => s + Number(i.balance_due ?? (i.status === "paid" ? 0 : i.total)),
    0
  );
  const collected = invoices.reduce(
    (s, i) => s + Number(i.amount_paid ?? (i.status === "paid" ? i.total : 0)),
    0
  );

  const overdueAmount = invoices
    .filter((i) => displayStatus(i) === "overdue")
    .reduce((s, i) => s + Number(i.balance_due ?? i.total), 0);
  const remainingOutstanding = Math.max(0, outstanding - overdueAmount);

  const customerSegments: ChartSegment[] = [
    { label: "Collected", value: collected, color: "#10b981" },
    { label: "Outstanding", value: remainingOutstanding, color: "#3b82f6" },
    ...(overdueAmount > 0
      ? [{ label: "Overdue", value: overdueAmount, color: "#f43f5e" }]
      : []),
  ].filter((s) => s.value > 0);

  if (editing) {
    return (
      <div className="max-w-3xl">
        <PageHeader back={{ href: `/customers/${id}`, label: name }} title="Edit customer" />
        <ErrorBanner message={error} />
        <CustomerForm initial={customer} onSubmit={onSave} busy={busy} submitLabel="Save changes" onCancel={() => setEditing(false)} />
      </div>
    );
  }

  return (
    <>
      <PageHeader
        back={{ href: "/customers", label: "Customers" }}
        title={name}
        actions={
          <>
            <button type="button" onClick={() => setEditing(true)} className={btnSecondary}>
              <Icon name="edit" className="text-[18px]" />
              Edit
            </button>
            <Link href={`/invoices/new?customer=${id}`} className={btnPrimary}>
              <Icon name="add" className="text-[18px]" />
              New invoice
            </Link>
          </>
        }
      />
      <ErrorBanner message={error} />

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-[320px_1fr]">
        <aside className="space-y-6">
          <div className={`${card} p-5`}>
            <div className="flex items-center gap-4">
              <Avatar name={name} size="lg" />
              <div className="min-w-0">
                <p className="truncate text-base font-semibold text-ink">
                  {customer.primary_contact} {customer.first_name} {customer.last_name}
                </p>
                <p className="text-sm capitalize text-muted">{customer.customer_type || "Customer"}</p>
              </div>
            </div>
            <dl className="mt-4 divide-y divide-line-soft border-t border-line-soft">
              <InfoRow icon="mail" label="Email">
                <a href={`mailto:${customer.email}`} className="text-accent hover:underline">
                  {customer.email}
                </a>
              </InfoRow>
              <InfoRow icon="call" label="Phone / Mobile">
                {[customer.phone, customer.mobile].filter(Boolean).join(" · ")}
              </InfoRow>
              <InfoRow icon="apartment" label="Company">{customer.company_name}</InfoRow>
              <InfoRow icon="language" label="Website">{customer.website}</InfoRow>
              <InfoRow icon="payments" label="Currency / Language">
                {[customer.currency, customer.Portal_Language].filter(Boolean).join(" · ")}
              </InfoRow>
            </dl>
          </div>
          <button
            type="button"
            onClick={() => setShowDeleteModal(true)}
            disabled={busy}
            className={`${btnDanger} w-full`}
          >
            <Icon name="delete" className="text-[18px]" />
            Delete customer
          </button>
        </aside>

        <div className="space-y-6">
          <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
            {[
              ["Invoices", String(invoices.length)],
              ["Total billed", formatMoney(total)],
              ["Collected", formatMoney(collected)],
              ["Outstanding", formatMoney(outstanding)],
            ].map(([label, value]) => (
              <div key={label} className={`${card} p-4`}>
                <p className="text-xs text-muted">{label}</p>
                <p className="tabular mt-1 truncate text-lg font-semibold text-ink">{value}</p>
              </div>
            ))}
          </div>

          {invoices.length > 0 && total > 0 && customerSegments.length > 0 && (
            <Card
              title="Payment Breakdown"
              description={`Share of collected vs outstanding balances (${customer.currency})`}
            >
              <PieChart
                segments={customerSegments}
                size={160}
              />
            </Card>
          )}

          <Card title="Invoices" padded={false}>
            {invoices.length === 0 ? (
              <EmptyState
                icon="receipt_long"
                title="No invoices yet"
                description={`Create the first invoice for ${name}.`}
                action={
                  <Link href={`/invoices/new?customer=${id}`} className={btnPrimary}>
                    New invoice
                  </Link>
                }
              />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[520px]">
                  <thead>
                    <tr>
                      <th className={th}>Invoice</th>
                      <th className={th}>Due</th>
                      <th className={th}>Status</th>
                      <th className={`${th} text-right`}>Amount</th>
                    </tr>
                  </thead>
                  <tbody>
                    {invoices.map((inv) => (
                      <tr key={inv.id} className={trLink} onClick={() => router.push(`/invoices/${inv.id}`)}>
                        <td className={td}>
                          <Link href={`/invoices/${inv.id}`} className="font-medium text-ink hover:text-accent">
                            {inv.invoice_number}
                          </Link>
                          <p className="max-w-[240px] truncate text-xs text-muted">{inv.subject}</p>
                        </td>
                        <td className={`${td} text-muted`}>{formatDate(inv.due_date)}</td>
                        <td className={td}>
                          <StatusBadge status={displayStatus(inv)} />
                        </td>
                        <td className={`${td} tabular text-right font-medium`}>
                          {formatMoney(inv.total)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </div>
      </div>

      <ConfirmModal
        isOpen={showDeleteModal}
        title="Delete customer"
        description={
          <>
            Are you sure you want to delete <strong className="text-ink">{name}</strong>
            {invoices.length > 0 && (
              <>
                {" "}and their{" "}
                <strong className="text-ink">
                  {invoices.length} invoice{invoices.length === 1 ? "" : "s"}
                </strong>
              </>
            )}
            ? This action cannot be undone.
          </>
        }
        confirmText="Delete customer"
        busy={busy}
        onConfirm={onDelete}
        onClose={() => setShowDeleteModal(false)}
      />
    </>
  );
}
