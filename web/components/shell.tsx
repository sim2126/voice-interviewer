import { AudioLines, CircleAlert, LoaderCircle } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

export function Header({ children, compact = false }: { children?: ReactNode; compact?: boolean }) {
  return (
    <header className="site-header">
      <div className="header-inner">
        <Link href="/" className="brand" aria-label="First Round home">
          <span className="brand-icon"><AudioLines size={19} strokeWidth={2.1} aria-hidden /></span>
          <span>First Round</span>
        </Link>
        {compact ? children : (
          <nav aria-label="Main navigation" className="site-nav">
            <Link href="/architecture">Architecture</Link>
            <Link href="/workspace">Workspace</Link>
          </nav>
        )}
      </div>
    </header>
  );
}

export function Notice({ children, warning = false }: { children: ReactNode; warning?: boolean }) {
  return (
    <div className={`notice${warning ? " notice-warning" : ""}`} role={warning ? "alert" : undefined}>
      {warning && <CircleAlert size={18} aria-hidden />}
      <div>{children}</div>
    </div>
  );
}

export function Loading({ children = "Loading…" }: { children?: ReactNode }) {
  return <div className="loading" role="status"><LoaderCircle className="spinner" size={19} aria-hidden />{children}</div>;
}

export function Status({ label, tone = "neutral" }: { label: string; tone?: "neutral" | "blue" | "amber" }) {
  return <span className={`status-tag status-${tone}`}><span className="status-dot" aria-hidden />{label}</span>;
}
