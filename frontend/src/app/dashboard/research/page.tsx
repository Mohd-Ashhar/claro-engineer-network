"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { PageHeader } from "@/components/dashboard-shell";
import { Pagination } from "@/components/pagination";
import { EmptyState, QueryState } from "@/components/query-state";
import { StatusBadge } from "@/components/status-badge";
import { buttonVariants } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { apiPage, type Schemas } from "@/lib/api/client";
import { formatDateTime, formatUsd } from "@/lib/format";
import { usePermissions } from "@/lib/session";

export default function ResearchPage() {
  const [page, setPage] = useState(1);
  const { canOperate } = usePermissions();
  const query = useQuery({
    queryKey: ["runs", page],
    queryFn: () => apiPage<Schemas["RunListItem"][]>(`/runs?page=${page}&limit=20`),
    placeholderData: keepPreviousData,
    refetchInterval: 10_000,
  });
  const newResearch = canOperate && (
    <Link href="/dashboard/research/new" className={buttonVariants()}>
      New research
    </Link>
  );
  return (
    <>
      <PageHeader title="Research" description="Each run turns one goal into checked businesses." actions={newResearch} />
      <QueryState query={query}>
        {({ data, meta }) =>
          data.length === 0 ? (
            <EmptyState title="No research yet">Start with a goal such as “Find 20 solar installers near Warangal”.</EmptyState>
          ) : (
            <div className="space-y-4">
              <div className="rounded-lg border bg-card">
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Goal</TableHead>
                      <TableHead>Status</TableHead>
                      <TableHead className="text-right">Found</TableHead>
                      <TableHead className="text-right">Verified</TableHead>
                      <TableHead className="text-right">Cost</TableHead>
                      <TableHead>Started</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {data.map((run) => (
                      <TableRow key={run.id}>
                        <TableCell className="max-w-48 sm:max-w-sm">
                          <Link href={`/dashboard/research/${run.id}`} className="block truncate font-medium hover:underline">
                            {run.goal}
                          </Link>
                          {run.current_stage && run.status !== "completed" && (
                            <span className="text-xs text-muted-foreground">{run.current_stage}</span>
                          )}
                        </TableCell>
                        <TableCell>
                          <StatusBadge status={run.status} />
                        </TableCell>
                        <TableCell className="text-right tabular-nums">{run.businesses_discovered}</TableCell>
                        <TableCell className="text-right tabular-nums">{run.businesses_verified}</TableCell>
                        <TableCell className="text-right tabular-nums">{formatUsd(run.estimated_cost)}</TableCell>
                        <TableCell className="whitespace-nowrap text-muted-foreground">
                          {formatDateTime(run.created_at)}
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </div>
              <Pagination meta={meta} onPage={setPage} />
            </div>
          )
        }
      </QueryState>
    </>
  );
}
