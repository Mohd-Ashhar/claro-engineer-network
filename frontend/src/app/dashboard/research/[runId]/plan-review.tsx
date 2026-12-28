"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";
import { useId, useState } from "react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { api, type Schemas } from "@/lib/api/client";
import { formatDateTime } from "@/lib/format";
import { label } from "@/lib/labels";

type Run = Schemas["RunDetail"];
type Plan = Schemas["SearchPlan"];
type Row = { id: number; query: string; category: string; reason: string };

export function PlanReview({ run, plan, canEdit }: { run: Run; plan: Plan; canEdit: boolean }) {
  const { goal } = plan;
  const waiting = run.awaiting === "plan_confirmation";
  const facts = [
    ["Partners needed", goal.target_count],
    ["Businesses to look for", goal.discovery_target],
    ["Area", `${goal.districts.join(" and ")}, ${goal.state}`],
    ["Business types", goal.categories.map(label).join(", ")],
    ["Languages", goal.languages.map(label).join(", ")],
    ["Other requirements", goal.requirements.join(", ") || "None stated"],
  ] as const;
  const notes = [...(goal.notes ?? []), ...(plan.notes ?? [])];

  return (
    <section className="rounded-lg border bg-card">
      <header className="border-b px-4 py-3">
        <h2 className="font-medium">{waiting ? "Review the research plan" : "Research plan"}</h2>
        <p className="text-sm text-muted-foreground">
          {waiting
            ? "Nothing is searched until you confirm. You can change, remove or add queries."
            : plan.confirmed_at
              ? `Confirmed ${formatDateTime(plan.confirmed_at)}${plan.edited ? ", with changes" : ""}`
              : "Being prepared"}
        </p>
      </header>
      <div className="space-y-5 p-4">
        <dl className="grid gap-x-6 gap-y-3 text-sm sm:grid-cols-2">
          {facts.map(([name, value]) => (
            <div key={name}>
              <dt className="text-xs text-muted-foreground">{name}</dt>
              <dd className="font-medium">{value}</dd>
            </div>
          ))}
        </dl>
        {notes.length > 0 && (
          <Alert role="note">
            <AlertDescription>
              {notes.map((note) => (
                <p key={note}>{note}</p>
              ))}
            </AlertDescription>
          </Alert>
        )}
        {waiting && canEdit ? <QueryEditor run={run} plan={plan} /> : <QueryList plan={plan} />}
      </div>
    </section>
  );
}

function QueryList({ plan }: { plan: Plan }) {
  if (!plan.queries?.length) return null;
  return (
    <ul className="divide-y rounded-lg border text-sm">
      {plan.queries.map((q) => (
        <li key={q.query} className="flex flex-wrap justify-between gap-x-4 px-3 py-2">
          <span>{q.query}</span>
          <span className="text-muted-foreground">{label(q.category)}</span>
        </li>
      ))}
    </ul>
  );
}

function QueryEditor({ run, plan }: { run: Run; plan: Plan }) {
  const queryClient = useQueryClient();
  const formId = useId();
  const [rows, setRows] = useState<Row[]>(() =>
    (plan.queries ?? []).map((q, id) => ({ id, query: q.query, category: q.category, reason: q.reason ?? "" })),
  );
  const options = useQuery({
    queryKey: ["goal-options"],
    queryFn: () => api<Schemas["GoalOptions"]>("/goals/options"),
    staleTime: Infinity,
  });
  const min = options.data?.min_queries ?? 1;
  const max = options.data?.max_queries ?? rows.length;
  const usable = rows.filter((r) => r.query.trim().length >= 5);
  const problem =
    usable.length < rows.length
      ? "Each query needs at least 5 characters."
      : rows.length < min
        ? `Keep at least ${min} queries.`
        : null;

  const confirm = useMutation({
    mutationFn: () =>
      api<Run>(`/runs/${run.id}/confirm-plan`, {
        method: "POST",
        body: { queries: rows.map(({ query, category, reason }) => ({ query, category, reason })) },
      }),
    onSuccess: (updated) => queryClient.setQueryData(["run", run.id], updated),
  });
  const edit = (id: number, change: Partial<Row>) =>
    setRows((current) => current.map((r) => (r.id === id ? { ...r, ...change } : r)));

  return (
    <form
      id={formId}
      className="space-y-3"
      onSubmit={(event) => {
        event.preventDefault();
        confirm.mutate();
      }}
    >
      <ul className="space-y-3">
        {rows.map((row, index) => (
          <li key={row.id} className="grid gap-x-2 gap-y-1 sm:grid-cols-[minmax(0,1fr)_12rem_auto]">
            <Input
              aria-label={`Query ${index + 1}`}
              value={row.query}
              maxLength={200}
              onChange={(e) => edit(row.id, { query: e.target.value, reason: "" })}
            />
            <NativeSelect
              aria-label={`Category of query ${index + 1}`}
              value={row.category}
              onChange={(e) => edit(row.id, { category: e.target.value })}
            >
              {(options.data?.query_categories ?? [row.category]).map((c) => (
                <option key={c} value={c}>
                  {label(c)}
                </option>
              ))}
            </NativeSelect>
            <Button
              type="button"
              variant="ghost"
              size="icon"
              aria-label={`Remove query ${index + 1}`}
              onClick={() => setRows((current) => current.filter((r) => r.id !== row.id))}
            >
              <Trash2 />
            </Button>
            {row.reason && <p className="text-xs text-muted-foreground sm:col-span-3">{row.reason}</p>}
          </li>
        ))}
      </ul>
      {(problem || confirm.isError) && (
        <p role="alert" className="text-sm text-destructive">
          {problem ?? confirm.error?.message}
        </p>
      )}
      <div className="flex flex-wrap justify-between gap-2">
        <Button
          type="button"
          variant="outline"
          disabled={rows.length >= max}
          onClick={() =>
            setRows((current) => [
              ...current,
              { id: Math.max(-1, ...current.map((r) => r.id)) + 1, query: "", category: "solar_installer", reason: "" },
            ])
          }
        >
          <Plus /> Add query
        </Button>
        <Button type="submit" disabled={!!problem || confirm.isPending}>
          {confirm.isPending ? "Confirming…" : `Confirm plan with ${rows.length} queries`}
        </Button>
      </div>
    </form>
  );
}
