import type { ReactNode } from "react";
import Icon from "./Icon";
import { Logo } from "./AppShell";

const FEATURES = [
  { icon: "receipt_long", text: "Line-itemed invoices with auto numbering" },
  { icon: "picture_as_pdf", text: "One-click PDF export and email delivery" },
  { icon: "insights", text: "See what's paid, outstanding and overdue" },
];

export default function AuthLayout({
  title,
  subtitle,
  footer,
  children,
}: {
  title: string;
  subtitle: string;
  footer: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="grid min-h-screen lg:grid-cols-2">
      <div className="relative hidden overflow-hidden bg-gradient-to-br from-indigo-600 via-indigo-700 to-violet-900 p-12 text-white lg:flex lg:flex-col">
        <div className="absolute inset-0 bg-[radial-gradient(rgba(255,255,255,0.12)_1px,transparent_1px)] [background-size:24px_24px] opacity-30" />
        <div className="absolute -right-24 -top-24 h-96 w-96 rounded-full bg-white/10 blur-3xl" />
        <div className="absolute -bottom-32 -left-16 h-96 w-96 rounded-full bg-violet-400/20 blur-3xl" />
        <div className="relative flex items-center gap-2.5">
          <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-white/15 ring-1 ring-white/25 backdrop-blur-sm">
            <Icon name="receipt_long" className="text-[20px]" />
          </span>
          <span className="text-lg font-semibold tracking-tight">InvoicePro</span>
        </div>
        <div className="relative mt-auto max-w-md">
          <span className="mb-4 inline-flex items-center gap-1.5 rounded-full bg-white/10 px-3 py-1 text-xs font-medium text-indigo-100 ring-1 ring-white/15 backdrop-blur-sm">
            <Icon name="auto_awesome" className="text-[14px]" />
            Modern Billing Platform
          </span>
          <h2 className="text-3xl font-semibold leading-tight tracking-tight">Get paid faster with invoices that look the part.</h2>
          <ul className="mt-8 space-y-3">
            {FEATURES.map((f) => (
              <li
                key={f.icon}
                className="flex items-center gap-3.5 rounded-xl border border-white/10 bg-white/10 px-4 py-3 text-sm text-indigo-50 backdrop-blur-sm"
              >
                <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-white/15">
                  <Icon name={f.icon} className="text-[18px] text-white" />
                </span>
                {f.text}
              </li>
            ))}
          </ul>
        </div>
        <p className="relative mt-16 text-sm text-indigo-200/80">© {new Date().getFullYear()} InvoicePro</p>
      </div>

      <div className="flex items-center justify-center bg-canvas px-6 py-12">
        <div className="w-full max-w-sm animate-fade-in rounded-2xl border border-line/80 bg-white p-8 shadow-[0_8px_30px_rgba(15,23,42,0.04)]">
          <div className="mb-8 lg:hidden">
            <Logo />
          </div>
          <h1 className="text-2xl font-semibold tracking-tight text-ink">{title}</h1>
          <p className="mt-1.5 text-sm text-muted">{subtitle}</p>
          <div className="mt-7">{children}</div>
          <p className="mt-7 text-center text-sm text-muted">{footer}</p>
        </div>
      </div>
    </div>
  );
}
