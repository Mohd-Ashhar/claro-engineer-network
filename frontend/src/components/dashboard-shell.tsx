"use client";

import { useQueryClient } from "@tanstack/react-query";
import {
  Building2,
  ChartColumn,
  ClipboardCheck,
  LayoutDashboard,
  LogOut,
  Megaphone,
  ScrollText,
  Search,
  Trophy,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { Button } from "@/components/ui/button";
import { humanize } from "@/lib/format";
import { useMe } from "@/lib/session";
import { supabaseBrowser } from "@/lib/supabase/client";
import { cn } from "@/lib/utils";

const LINKS = [
  { href: "/dashboard", label: "Overview", icon: LayoutDashboard },
  { href: "/dashboard/research", label: "Research", icon: Search },
  { href: "/dashboard/businesses", label: "Businesses", icon: Building2 },
  { href: "/dashboard/campaigns", label: "Campaigns", icon: Megaphone },
  { href: "/dashboard/analytics", label: "Analytics", icon: ChartColumn },
  { href: "/network/leaderboard", label: "Leaderboard", icon: Trophy },
  { href: "/dashboard/evaluations", label: "Evaluations", icon: ClipboardCheck },
  { href: "/dashboard/system/logs", label: "Execution logs", icon: ScrollText },
];

export function DashboardShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const queryClient = useQueryClient();
  const me = useMe();

  async function signOut() {
    await supabaseBrowser().auth.signOut();
    queryClient.clear();
    router.replace("/login");
    router.refresh();
  }

  return (
    <div className="flex min-h-full flex-1 flex-col md:flex-row">
      <aside className="flex shrink-0 flex-col border-b bg-card md:sticky md:top-0 md:h-screen md:w-60 md:border-r md:border-b-0">
        <div className="px-5 pt-4 md:py-5">
          <p className="text-xs font-semibold text-primary">Claro Energy</p>
          <p className="font-semibold tracking-tight">Engineer Network</p>
        </div>
        <nav aria-label="Main" className="flex gap-1 overflow-x-auto px-3 py-2 md:flex-1 md:flex-col">
          {LINKS.map(({ href, label, icon: Icon }) => {
            const active = href === "/dashboard" ? pathname === href : pathname.startsWith(href);
            return (
              <Link
                key={href}
                href={href}
                aria-current={active ? "page" : undefined}
                className={cn(
                  "flex items-center gap-2.5 rounded-md px-3 py-2 text-sm whitespace-nowrap hover:bg-muted",
                  active && "bg-accent font-medium text-accent-foreground hover:bg-accent",
                )}
              >
                <Icon className="size-4" aria-hidden />
                {label}
              </Link>
            );
          })}
        </nav>
        <div className="flex items-center justify-between gap-2 border-t px-5 py-3 text-sm">
          <div className="min-w-0">
            <p className="truncate font-medium">{me.data?.full_name ?? me.data?.email ?? " "}</p>
            <p className="text-xs text-muted-foreground">{me.data ? humanize(me.data.role) : " "}</p>
          </div>
          <Button variant="ghost" size="icon" onClick={signOut} aria-label="Sign out">
            <LogOut />
          </Button>
        </div>
      </aside>
      <main className="min-w-0 flex-1 px-4 py-6 md:px-8 md:py-8">
        <div className="mx-auto max-w-6xl space-y-6">{children}</div>
      </main>
    </div>
  );
}

export function PageHeader({
  title,
  description,
  actions,
}: {
  title: string;
  description?: React.ReactNode;
  actions?: React.ReactNode;
}) {
  return (
    <header className="flex flex-wrap items-start justify-between gap-3">
      <div className="space-y-1">
        <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
        {description && <div className="text-sm text-muted-foreground">{description}</div>}
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </header>
  );
}
