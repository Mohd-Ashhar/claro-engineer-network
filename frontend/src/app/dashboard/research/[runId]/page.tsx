"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { use } from "react";
import { toast } from "sonner";
import { PageHeader } from "@/components/dashboard-shell";
import { ExecutionLogTable } from "@/components/execution-log-table";
import { QueryState } from "@/components/query-state";
import { StatusBadge } from "@/components/status-badge";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { api, apiPage, type Schemas } from "@/lib/api/client";
import { formatDateTime, formatUsd } from "@/lib/format";
import { usePermissions } from "@/lib/session";
import { PlanReview } from "./plan-review";
import { RunTimeline } from "./run-timeline";

type Run = Schemas["RunDetail"];

const isMoving = (run: Run) =>
  run.status === "pending" || run.status === "running" || (run.status === "paused" && !run.awaiting);

export default function RunPage({ params }: PageProps<"/dashboard/research/[runId]">) {
  const { runId } = use(params);
  const query = useQuery({
    queryKey: ["run", runId],
    queryFn: () => api<Run>(`/runs/${runId}`),
    refetchInterval: ({ state }) => (state.data && isMoving(state.data) ? 2_000 : 15_000),
  });
  return <QueryState query={query}>{(run) => <RunView run={run} />}</QueryState>;
}

function RunView({ run }: { run: Run }) {
  const { canOperate } = usePermissions();
  const queryClient = useQueryClient();
  const moving = isMoving(run);
  const logs = useQuery({
    queryKey: ["run-logs", run.id],
    queryFn: () => apiPage<Schemas["ExecutionLog"][]>(`/runs/${run.id}/logs?limit=50`),
    refetchInterval: moving ? 2_000 : false,
  });
  const change = useMutation({
    mutationFn: (action: "cancel" | "resume") => api<Run>(`/runs/${run.id}/${action}`, { method: "POST" }),
    onSuccess: (updated) => {
      queryClient.setQueryData(["run", run.id], updated);
      void queryClient.invalidateQueries({ queryKey: ["run-logs", run.id] });
    },
    onError: (error) => toast.error(error.message),
  });
  const active = moving || run.status === "paused";

  return (
    <>
      <PageHeader
        title={run.goal}
        description={
          <span className="flex flex-wrap items-center gap-2">
            <StatusBadge status={run.status} />
            {run.target_count} partners in {run.district} · started {formatDateTime(run.created_at)}
          </span>
        }
        actions={
          canOperate && (
            <>
              {active && (
                <Button variant="outline" disabled={change.isPending} onClick={() => change.mutate("cancel")}>
                  Cancel research
                </Button>
              )}
              {run.status === "failed" && (
                <Button disabled={change.isPending} onClick={() => change.mutate("resume")}>
                  Continue from last step
                </Button>
              )}
            </>
          )
        }
      />
      {run.error_message && (
        <Alert variant="destructive">
          <AlertTitle>Research stopped</AlertTitle>
          <AlertDescription>{run.error_message}</AlertDescription>
        </Alert>
      )}
      <div className="grid items-start gap-6 lg:grid-cols-[18rem_minmax(0,1fr)]">
        <div className="space-y-6">
          <RunTimeline stages={run.stages} />
          <Metrics metrics={run.metrics} />
        </div>
        <div className="min-w-0 space-y-6">
          {run.plan && <PlanReview key={run.awaiting ?? "decided"} run={run} plan={run.plan} canEdit={canOperate} />}
          <section className="space-y-3">
            <h2 className="font-medium">Execution log</h2>
            <QueryState query={logs}>{({ data }) => <ExecutionLogTable logs={data} />}</QueryState>
          </section>
        </div>
      </div>
    </>
  );
}

function Metrics({ metrics }: { metrics: Schemas["RunMetrics"] }) {
  const rows = [
    ["Search queries", metrics.queries],
    ["Sources", metrics.sources],
    ["Sources failed", metrics.sources_failed],
    ["Businesses", metrics.businesses],
    ["Possible duplicates", metrics.duplicates_found],
    ["Verified", metrics.businesses_verified],
    ["Errors", metrics.errors],
    ["Retries", metrics.retries],
    ["Tokens", metrics.total_tokens.toLocaleString("en-IN")],
    ["AI cost", formatUsd(metrics.ai_cost)],
    ["Search cost", formatUsd(metrics.search_cost)],
  ] as const;
  return (
    <section className="rounded-lg border bg-card">
      <h2 className="border-b px-4 py-3 text-sm font-medium">Figures</h2>
      <dl className="divide-y text-sm">
        {rows.map(([name, value]) => (
          <div key={name} className="flex justify-between gap-4 px-4 py-2">
            <dt className="text-muted-foreground">{name}</dt>
            <dd className="font-medium tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}
