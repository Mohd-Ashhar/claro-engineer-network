"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { BudgetMeter } from "@/components/budget-meter";
import { FormField } from "@/components/form-field";
import { Pagination } from "@/components/pagination";
import { EmptyState, QueryState } from "@/components/query-state";
import { StatusBadge } from "@/components/status-badge";
import { Button } from "@/components/ui/button";
import { NativeSelect } from "@/components/ui/native-select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { api, apiPage, type Schemas } from "@/lib/api/client";
import { formatDate, formatRupees } from "@/lib/format";
import { label } from "@/lib/labels";

type Campaign = Schemas["CampaignListItem"];

const APPROVAL: Record<Campaign["status"], string> = {
  draft: "Not submitted",
  pending_approval: "Waiting for a decision",
  needs_revision: "Changes requested",
  approved: "Approved",
  paused: "Approved",
  completed: "Approved",
  rejected: "Rejected",
};

/** The filters live in the address, so returning from a campaign shows the same list. */
export function CampaignList() {
  const params = useSearchParams();
  const campaigns = useQuery({
    queryKey: ["campaigns", params.toString()],
    queryFn: () => apiPage<Campaign[]>(`/campaigns?${params}`),
    placeholderData: keepPreviousData,
  });
  const budget = useQuery({ queryKey: ["budget"], queryFn: () => api<Schemas["BudgetStatus"]>("/budget") });

  function change(key: string, value: string) {
    const next = new URLSearchParams(window.location.search);
    if (value) next.set(key, value);
    else next.delete(key);
    if (key !== "page") next.delete("page");
    window.history.replaceState(null, "", `?${next}`);
  }

  const filtered = params.has("status") || params.has("run_id");
  return (
    <div className="space-y-6">
      <section className="space-y-3 rounded-lg border bg-card p-4">
        <h2 className="text-sm font-medium">Budget for all campaigns</h2>
        <QueryState query={budget} rows={1}>
          {(data) => <BudgetMeter budget={data} />}
        </QueryState>
      </section>
      <div className="flex flex-wrap items-end gap-3">
        <div className="w-52">
          <FormField id="status" label="Status">
            <NativeSelect id="status" value={params.get("status") ?? ""} onChange={(e) => change("status", e.target.value)}>
              <option value="">All</option>
              {Object.keys(APPROVAL).map((status) => (
                <option key={status} value={status}>
                  {label(status)}
                </option>
              ))}
            </NativeSelect>
          </FormField>
        </div>
        {params.has("run_id") && <p className="py-1.5 text-sm text-muted-foreground">Showing one research run.</p>}
        {filtered && (
          <Button variant="outline" onClick={() => window.history.replaceState(null, "", "?")}>
            Clear filters
          </Button>
        )}
      </div>
      <QueryState query={campaigns}>
        {({ data, meta }) =>
          data.length === 0 ? (
            <EmptyState title={filtered ? "No campaign matches these filters" : "No campaigns yet"}>
              {!filtered && "A research run writes one for each group of businesses that passed the checks."}
            </EmptyState>
          ) : (
            <div className="space-y-4">
              <CampaignTable campaigns={data} />
              <Pagination meta={meta} onPage={(page) => change("page", String(page))} />
            </div>
          )
        }
      </QueryState>
    </div>
  );
}

function CampaignTable({ campaigns }: { campaigns: Campaign[] }) {
  return (
    <div className="rounded-lg border bg-card">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Campaign</TableHead>
            <TableHead>Group</TableHead>
            <TableHead className="text-right">Businesses</TableHead>
            <TableHead className="text-right">Proposed budget</TableHead>
            <TableHead>Status</TableHead>
            <TableHead>Approval</TableHead>
            <TableHead>Created</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {campaigns.map((c) => (
            <TableRow key={c.id}>
              <TableCell className="min-w-56 whitespace-normal">
                <Link href={`/dashboard/campaigns/${c.id}`} className="font-medium hover:underline">
                  {c.campaign_name}
                </Link>
                {c.open_problems > 0 && (
                  <p className="text-xs text-destructive">
                    {c.open_problems} {c.open_problems === 1 ? "problem" : "problems"} to solve
                  </p>
                )}
              </TableCell>
              <TableCell>{c.segment_name}</TableCell>
              <TableCell className="text-right tabular-nums">{c.audience_size}</TableCell>
              <TableCell className="text-right tabular-nums">{formatRupees(c.proposed_budget)}</TableCell>
              <TableCell>
                <StatusBadge status={c.status} />
              </TableCell>
              <TableCell className="text-muted-foreground">{APPROVAL[c.status]}</TableCell>
              <TableCell className="text-muted-foreground">{formatDate(c.created_at)}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}
