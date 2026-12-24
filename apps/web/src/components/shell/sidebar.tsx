"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Wordmark } from "@/components/brand";
import { NAV_PRIMARY, NAV_SECONDARY, isActive, type NavItem } from "@/components/shell/nav";
import { cn } from "@/lib/cn";
import { useNotifications } from "@/lib/notifications-context";

function NavLink({
  item,
  onNavigate,
  badge,
  badgeLabel = "unread",
}: {
  item: NavItem;
  onNavigate?: () => void;
  badge?: number;
  badgeLabel?: string;
}) {
  const pathname = usePathname();
  const active = isActive(pathname, item.href);
  const Icon = item.icon;
  return (
    <Link
      href={item.href}
      onClick={onNavigate}
      aria-current={active ? "page" : undefined}
      className={cn(
        "group relative flex h-9 items-center gap-3 rounded-[var(--radius-md)] px-3 text-sm",
        "transition-colors duration-200",
        active ? "bg-accent-soft text-ink" : "text-ink-2 hover:bg-surface-hover hover:text-ink",
      )}
    >
      {active && (
        <span
          aria-hidden
          className="absolute top-2 bottom-2 left-0 w-[2px] rounded-full bg-accent shadow-[0_0_8px_var(--glow)]"
        />
      )}
      <Icon className={cn("size-4 shrink-0", active ? "text-accent" : "text-muted group-hover:text-ink-2")} aria-hidden />
      <span className="truncate">{item.label}</span>
      {badge ? (
        <span className="ml-auto rounded-full bg-accent px-1.5 py-px text-[10px] font-semibold text-accent-ink">
          <span className="sr-only">, </span>
          {badge > 99 ? "99+" : badge}
          <span className="sr-only"> {badgeLabel}</span>
        </span>
      ) : null}
    </Link>
  );
}

export function SidebarContent({ onNavigate }: { onNavigate?: () => void }) {
  const { unread, pendingApprovals } = useNotifications();
  return (
    <div className="flex h-full flex-col gap-6 px-3 py-4">
      <div className="px-2">
        <Wordmark />
      </div>
      <nav aria-label="Primary" className="flex flex-col gap-0.5">
        {NAV_PRIMARY.map((item) => (
          <NavLink
            key={item.href}
            item={item}
            onNavigate={onNavigate}
            badge={item.href === "/agents" ? pendingApprovals : undefined}
            badgeLabel="waiting for your approval"
          />
        ))}
      </nav>
      <div className="mx-2 h-px bg-border" />
      <nav aria-label="System" className="flex flex-col gap-0.5">
        {NAV_SECONDARY.map((item) => (
          <NavLink
            key={item.href}
            item={item}
            onNavigate={onNavigate}
            badge={item.href === "/notifications" ? unread : undefined}
          />
        ))}
      </nav>
      <p className="mt-auto px-2 text-[11px] leading-relaxed text-muted">
        Local core · 127.0.0.1
        <br />
        <kbd className="font-mono text-ink-2">Ctrl K</kbd> to search
      </p>
    </div>
  );
}

export function Sidebar() {
  return (
    <aside className="sticky top-0 hidden h-dvh w-60 shrink-0 border-r border-border bg-bg-elevated/60 backdrop-blur lg:block">
      <SidebarContent />
    </aside>
  );
}
