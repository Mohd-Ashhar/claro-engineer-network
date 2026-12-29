"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { EmptyState, QueryState } from "@/components/query-state";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { api, type Schemas } from "@/lib/api/client";
import { formatDateTime } from "@/lib/format";
import { label } from "@/lib/labels";
import { ConfidenceBadge } from "../responses";

type Data = Schemas["Recommendations"];

/** The AI words what to try next. The figures beside it are copied from the outcomes by code. */
export function Recommendations({ campaignId, canOperate }: { campaignId: string; canOperate: boolean }) {
  const queryClient = useQueryClient();
  const path = `/campaigns/${campaignId}/recommendations`;
  const query = useQuery({
    queryKey: ["recommendations", campaignId],
    queryFn: () => api<Data>(path),
    refetchInterval: ({ state }) => (state.data?.analysis === "running" ? 2_000 : false),
  });
  const analyse = useMutation({
    mutationFn: () => api<Data>(path, { method: "POST" }),
    onSuccess: (updated) => queryClient.setQueryData(["recommendations", campaignId], updated),
    onError: (error) => toast.error(error.message),
  });
  return (
    <section className="space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="font-medium">What to try next</h2>
          <p className="text-sm text-muted-foreground">Suggestions by the AI, based only on the outcomes above.</p>
        </div>
        {canOperate && query.data && (
          <Button
            variant="outline"
            disabled={analyse.isPending || query.data.analysis === "running" || !query.data.new_outcomes}
            onClick={() => analyse.mutate()}
          >
            {query.data.analysis === "running" ? "Analysing…" : "Analyse outcomes"}
          </Button>
        )}
      </div>
      <QueryState query={query} rows={2}>
        {({ items, analysis, error, new_outcomes }) => (
          <>
            {analysis === "failed" && (
              <Alert variant="destructive">
                <AlertTitle>The analysis did not finish</AlertTitle>
                <AlertDescription>{error ?? "Try again."}</AlertDescription>
              </Alert>
            )}
            {items.length > 0 ? (
              <ul className="space-y-3">
                {items.map((r) => (
                  <Suggestion key={r.id} item={r} />
                ))}
              </ul>
            ) : (
              <EmptyState title="No suggestions yet">
                {new_outcomes
                  ? "There are outcomes to analyse."
                  : "Record what at least one tester did, then let the AI analyse it."}
              </EmptyState>
            )}
          </>
        )}
      </QueryState>
    </section>
  );
}

function Suggestion({ item }: { item: Schemas["Recommendation"] }) {
  return (
    <li className="space-y-3 rounded-lg border bg-card p-4 text-sm">
      <div className="space-y-1">
        <p className="font-medium">{item.recommendation}</p>
        <p className="max-w-prose text-muted-foreground">{item.observation}</p>
      </div>
      <dl className="flex flex-wrap gap-x-6 gap-y-1">
        {Object.entries(item.figures).map(([name, value]) => (
          <div key={name} className="flex gap-1.5">
            <dt className="text-muted-foreground">{label(name)}</dt>
            <dd className="font-medium tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
      <p className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
        <ConfidenceBadge level={item.confidence_level} />
        {item.sample_size} {item.sample_size === 1 ? "tester" : "testers"}, {formatDateTime(item.created_at)}
      </p>
    </li>
  );
}
