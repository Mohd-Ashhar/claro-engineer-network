"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { use } from "react";
import { toast } from "sonner";
import { PageHeader } from "@/components/dashboard-shell";
import { ExecutionLogTable } from "@/components/execution-log-table";
import { QueryState } from "@/components/query-state";
import { StatusBadge } from "@/components/status-badge";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button, buttonVariants } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { api, apiPage, type Schemas } from "@/lib/api/client";
import { formatDateTime, formatRupees, formatUsd } from "@/lib/format";
import { label } from "@/lib/labels";
import { usePermissions } from "@/lib/session";
import { DuplicateReview } from "./duplicate-review";
import { PlanReview } from "./plan-review";
import { Retention } from "./retention";
import { RunCampaigns } from "./run-campaigns";
import { RunSources } from "./run-sources";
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
  const deleted = Boolean(run.review?.deleted_at);
  const planOpen = run.awaiting === "plan_confirmation";
  // Once the campaigns wait for a person, the research is done and cannot be cancelled.
  const canCancel = (moving || run.status === "paused") && run.awaiting !== "campaign_approval";
  const plan = run.plan && <PlanReview key={planOpen ? "open" : "decided"} run={run} plan={run.plan} canEdit={canOperate} />;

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
              {canCancel && (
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
      {run.review && <Retention run={run} />}
      <div className="grid items-start gap-6 lg:grid-cols-[18rem_minmax(0,1fr)]">
        <div className="space-y-6">
          <RunTimeline stages={run.stages} />
          <Metrics metrics={run.metrics} />
        </div>
        <div className="min-w-0 space-y-6">
          {planOpen && plan}
          {run.report && <Report report={run.report} />}
          {run.metrics.businesses > 0 && <Found run={run} />}
          {run.metrics.businesses_verified > 0 && <Checked run={run} />}
          <RunCampaigns run={run} />
          {!moving && run.metrics.duplicates_undecided > 0 && (
            <DuplicateReview runId={run.id} count={run.metrics.duplicates_undecided} />
          )}
          <Tabs defaultValue="log">
            <TabsList>
              <TabsTrigger value="log">Execution log</TabsTrigger>
              {run.metrics.sources > 0 && !deleted && <TabsTrigger value="sources">Sources ({run.metrics.sources})</TabsTrigger>}
              {plan && !planOpen && <TabsTrigger value="plan">Search plan</TabsTrigger>}
            </TabsList>
            <TabsContent value="log">
              <QueryState query={logs}>{({ data }) => <ExecutionLogTable logs={data} />}</QueryState>
            </TabsContent>
            <TabsContent value="sources">
              <RunSources runId={run.id} moving={moving} />
            </TabsContent>
            <TabsContent value="plan">{plan}</TabsContent>
          </Tabs>
          {!run.review && <Retention run={run} />}
        </div>
      </div>
    </>
  );
}

/** The lowest true count is shown first, because undecided pairs may turn out to be one business. */
function Found({ run }: { run: Run }) {
  const { businesses, businesses_at_least: atLeast, businesses_target: target } = run.metrics;
  const { duplicates_undecided: undecided, duplicates_merged: merged } = run.metrics;
  return (
    <section className="flex flex-wrap items-center justify-between gap-4 rounded-lg border bg-card p-4">
      <div className="space-y-1">
        <p className="text-lg font-semibold tabular-nums">
          {atLeast < businesses ? `At least ${atLeast}` : businesses} businesses found, target {target}
        </p>
        <p className="text-sm text-muted-foreground">
          {atLeast < businesses && `${businesses} records, of which some may be the same business. `}
          {merged > 0 && `${merged} ${merged === 1 ? "duplicate was" : "duplicates were"} joined. `}
          {undecided > 0 && `${undecided} ${undecided === 1 ? "pair needs" : "pairs need"} a person to decide. `}
          {(run.status === "completed" || run.awaiting === "campaign_approval") &&
            atLeast < target && "The searches found no more in this area."}
        </p>
      </div>
      {!run.review?.deleted_at && (
        <Link href={`/dashboard/businesses?run_id=${run.id}`} className={buttonVariants()}>
          View businesses
        </Link>
      )}
    </section>
  );
}

/** Written by the last step of the run. Says what the result does not show before anyone relies on it. */
function Report({ report }: { report: Schemas["RunReport"] }) {
  const approved = report.campaigns.approved ?? 0;
  return (
    <section className="space-y-3 rounded-lg border bg-card p-4">
      <div>
        <h2 className="font-medium">Run finished</h2>
        <p className="text-sm text-muted-foreground">
          {approved} {approved === 1 ? "campaign" : "campaigns"} approved,{" "}
          {formatRupees(report.budget_committed)} of the budget committed. AI cost {formatUsd(report.ai_cost)}, search
          cost {formatUsd(report.search_cost)}.
        </p>
      </div>
      {report.limitations.length > 0 && (
        <div className="space-y-1 text-sm">
          <h3 className="font-medium">Keep in mind</h3>
          <ul className="list-disc space-y-0.5 pl-5 text-muted-foreground">
            {report.limitations.map((text) => (
              <li key={text}>{text}</li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

const OUTCOMES = ["verified", "partially_verified", "needs_review", "insufficient_evidence"];

/** Outcomes of the in-depth check. Every status is a link to the businesses that have it. */
function Checked({ run }: { run: Run }) {
  const { businesses_verified: checked, verification_statuses: counts } = run.metrics;
  return (
    <section className="space-y-3 rounded-lg border bg-card p-4">
      <div>
        <h2 className="text-sm font-medium">{checked} businesses checked in depth</h2>
        <p className="text-sm text-muted-foreground">
          Chosen to cover different kinds of firms, including some that looked weak at first.
        </p>
      </div>
      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {OUTCOMES.map((status) => (
          <div key={status} className="flex flex-col-reverse justify-end rounded-md border px-3 py-2">
            <dt className="text-xs">
              {run.review?.deleted_at ? (
                label(status)
              ) : (
                <Link
                  href={`/dashboard/businesses?run_id=${run.id}&verification_status=${status}`}
                  className="text-primary hover:underline"
                >
                  {label(status)}
                </Link>
              )}
            </dt>
            <dd className="text-xl font-semibold tabular-nums">{counts[status] ?? 0}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

function Metrics({ metrics }: { metrics: Schemas["RunMetrics"] }) {
  const rows = [
    ["Search queries", metrics.queries],
    ["Sources found", metrics.sources],
    ["Sources read", metrics.sources_read],
    ["Sources not readable", metrics.sources_failed],
    ["Business records", metrics.businesses],
    ["Duplicates joined", metrics.duplicates_merged],
    ["Duplicates to decide", metrics.duplicates_undecided],
    ["Evidence items", metrics.evidence],
    ["Checked in depth", metrics.businesses_verified],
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
