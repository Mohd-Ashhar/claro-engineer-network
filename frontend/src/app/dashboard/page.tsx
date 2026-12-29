"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { BudgetMeter } from "@/components/budget-meter";
import { PageHeader } from "@/components/dashboard-shell";
import { EmptyState, QueryState } from "@/components/query-state";
import { StatusBadge } from "@/components/status-badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { api, type Schemas } from "@/lib/api/client";
import { formatDateTime, humanize } from "@/lib/format";

type Summary = Schemas["DashboardSummary"];

export default function OverviewPage() {
  const query = useQuery({
    queryKey: ["dashboard"],
    queryFn: () => api<Summary>("/dashboard/summary"),
    refetchInterval: 15_000,
  });
  return (
    <>
      <PageHeader title="Overview" description="Solar partner acquisition in Warangal and Hanamkonda." />
      <QueryState query={query} rows={6}>
        {(data) => <Overview data={data} />}
      </QueryState>
    </>
  );
}

function Overview({ data }: { data: Summary }) {
  const figures = [
    ["Research runs", data.research_runs],
    ["Businesses found", data.businesses_discovered],
    ["Verified", data.businesses_verified],
    ["Need review", data.businesses_needing_review],
    ["Awaiting approval", data.campaigns_awaiting_approval],
    ["Registrations", data.registrations],
  ] as const;
  return (
    <div className="space-y-6">
      <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border bg-border md:grid-cols-3 lg:grid-cols-6">
        {figures.map(([label, value]) => (
          <div key={label} className="bg-card px-4 py-4">
            <dt className="text-xs text-muted-foreground">{label}</dt>
            <dd className="mt-1 text-2xl font-semibold tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
      <Card>
        <CardHeader>
          <CardTitle>Campaign budget</CardTitle>
        </CardHeader>
        <CardContent>
          <BudgetMeter budget={data.budget} />
        </CardContent>
      </Card>
      <div className="grid gap-6 lg:grid-cols-3">
        <Recent title="Research runs" empty="No research yet">
          {data.recent_runs.map((run) => (
            <Row
              key={run.id}
              title={run.goal}
              href={`/dashboard/research/${run.id}`}
              detail={formatDateTime(run.created_at)}
              status={run.status}
            />
          ))}
        </Recent>
        <Recent title="Campaigns" empty="No campaigns yet">
          {data.recent_campaigns.map((c) => (
            <Row
              key={c.id}
              title={c.campaign_name}
              href={`/dashboard/campaigns/${c.id}`}
              detail={formatDateTime(c.created_at)}
              status={c.campaign_status}
            />
          ))}
        </Recent>
        <Recent title="Registrations" empty="No registrations yet">
          {data.recent_registrations.map((r) => (
            <Row
              key={r.id}
              title={r.display_name}
              detail={`${humanize(r.member_type)}, ${r.district} · ${formatDateTime(r.registered_at)}`}
            />
          ))}
        </Recent>
      </div>
    </div>
  );
}

function Recent({ title, empty, children }: { title: string; empty: string; children: React.ReactNode[] }) {
  return (
    <section className="space-y-3">
      <h2 className="font-medium">{title}</h2>
      {children.length ? (
        <ul className="divide-y rounded-lg border bg-card">{children}</ul>
      ) : (
        <EmptyState title={empty} />
      )}
    </section>
  );
}

function Row({ title, detail, status, href }: { title: string; detail: string; status?: string; href?: string }) {
  return (
    <li className="flex items-start justify-between gap-3 px-4 py-3">
      <div className="min-w-0">
        <p className="truncate text-sm font-medium">
          {href ? (
            <Link href={href} className="hover:underline">
              {title}
            </Link>
          ) : (
            title
          )}
        </p>
        <p className="text-xs text-muted-foreground">{detail}</p>
      </div>
      {status && <StatusBadge status={status} />}
    </li>
  );
}
