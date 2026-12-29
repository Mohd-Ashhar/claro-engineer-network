"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { toast } from "sonner";
import { PageHeader } from "@/components/dashboard-shell";
import { FormField } from "@/components/form-field";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import { Textarea } from "@/components/ui/textarea";
import { api, type Schemas } from "@/lib/api/client";
import { formatDate, formatDateTime } from "@/lib/format";
import { cn } from "@/lib/utils";
import { CaseForm } from "./case-form";
import { CATEGORIES, type Case } from "./questions";
import { Report } from "./report";

type Evaluation = Schemas["EvaluationDetail"];

export function EvaluationView({ evaluation }: { evaluation: Evaluation }) {
  const { cases } = evaluation;
  const assessed = cases.filter((c) => c.result).length;
  const [chosen, setChosen] = useState<string | null>(() => (cases.find((c) => !c.result) ?? null)?.id ?? null);
  const top = useRef<HTMLDivElement>(null);
  const current = cases.find((c) => c.id === chosen);

  function open(id: string | null) {
    setChosen(id);
    top.current?.scrollIntoView({ block: "start" });
  }

  return (
    <>
      <PageHeader
        title="Evaluation"
        description={
          <>
            {evaluation.goal} · {cases.length} cases, drawn {formatDateTime(evaluation.drawn_at)}
          </>
        }
      />
      {evaluation.data_deleted_at && (
        <Alert>
          <AlertTitle>The research data was deleted on {formatDate(evaluation.data_deleted_at)}</AlertTitle>
          <AlertDescription>The answers and the report stay. The cases themselves can no longer be shown.</AlertDescription>
        </Alert>
      )}
      <div className="space-y-1">
        <Progress value={(assessed / cases.length) * 100} aria-label="Assessed cases" />
        <p className="text-sm text-muted-foreground">
          {assessed} of {cases.length} cases assessed
        </p>
      </div>
      <div ref={top} className="grid scroll-mt-6 items-start gap-6 lg:grid-cols-[14rem_minmax(0,1fr)]">
        <nav aria-label="Cases" className="space-y-4 rounded-lg border bg-card p-4">
          {CATEGORIES.map(({ key, name }) => {
            const own = cases.filter((c) => c.category === key);
            if (own.length === 0) return null;
            return (
              <div key={key} className="space-y-1.5">
                <p className="text-xs font-medium text-muted-foreground">{name}</p>
                <div className="flex flex-wrap gap-1.5">
                  {own.map((c, i) => (
                    <button
                      key={c.id}
                      type="button"
                      onClick={() => open(c.id)}
                      aria-current={c.id === chosen ? "true" : undefined}
                      aria-label={`${name}, case ${i + 1}, ${c.result ? "assessed" : "open"}`}
                      className={cn(
                        "size-8 rounded-md border text-sm tabular-nums hover:bg-muted",
                        c.result && "border-emerald-200 bg-emerald-50 text-emerald-800",
                        c.id === chosen && "ring-2 ring-primary",
                      )}
                    >
                      {i + 1}
                    </button>
                  ))}
                </div>
              </div>
            );
          })}
          <Button
            variant={chosen === null ? "secondary" : "outline"}
            size="sm"
            className="w-full"
            onClick={() => open(null)}
          >
            Report
          </Button>
        </nav>
        <div className="min-w-0">
          {current ? (
            <CaseForm
              key={current.id}
              runId={evaluation.run_id}
              item={current}
              number={cases.filter((c) => c.category === current.category).indexOf(current) + 1}
              guide={evaluation.trust_guide}
              onNext={() => open(next(cases, current)?.id ?? null)}
            />
          ) : (
            <Closing evaluation={evaluation} open={cases.length - assessed} />
          )}
        </div>
      </div>
    </>
  );
}

/** The next case without an answer, starting after this one. */
function next(cases: Case[], current: Case) {
  const at = cases.indexOf(current);
  return [...cases.slice(at + 1), ...cases.slice(0, at)].find((c) => !c.result);
}

function Closing({ evaluation, open }: { evaluation: Evaluation; open: number }) {
  if (open > 0)
    return (
      <div className="rounded-lg border border-dashed px-6 py-10 text-center">
        <p className="font-medium">The report is not ready</p>
        <p className="mt-1 text-sm text-muted-foreground">
          {open} {open === 1 ? "case has" : "cases have"} no answer yet. A report on part of the cases could look better
          or worse than the truth.
        </p>
      </div>
    );
  return (
    <div className="space-y-6">
      <ConclusionForm evaluation={evaluation} />
      {evaluation.conclusion && <Report evaluation={evaluation} />}
    </div>
  );
}

function ConclusionForm({ evaluation }: { evaluation: Evaluation }) {
  const queryClient = useQueryClient();
  const [mistake, setMistake] = useState(evaluation.conclusion?.worst_mistake ?? "");
  const [action, setAction] = useState(evaluation.conclusion?.corrective_action ?? "");
  const save = useMutation({
    mutationFn: () =>
      api<Evaluation>(`/evaluations/${evaluation.run_id}/conclusion`, {
        method: "PUT",
        body: { worst_mistake: mistake, corrective_action: action },
      }),
    onSuccess: (updated) => {
      queryClient.setQueryData(["evaluation", evaluation.run_id], updated);
      void queryClient.invalidateQueries({ queryKey: ["evaluation-report", evaluation.run_id] });
      toast.success("Saved");
    },
  });
  return (
    <form
      className="space-y-4 rounded-lg border bg-card p-4"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      <h2 className="font-medium">Your conclusion</h2>
      <FormField id="mistake" label="What was the worst mistake?" hint="In your own words. It appears in the report.">
        <Textarea id="mistake" rows={3} maxLength={1000} value={mistake} onChange={(e) => setMistake(e.target.value)} />
      </FormField>
      <FormField id="action" label="What should be done about it?">
        <Textarea id="action" rows={3} maxLength={1000} value={action} onChange={(e) => setAction(e.target.value)} />
      </FormField>
      {save.isError && (
        <Alert variant="destructive">
          <AlertDescription>{save.error.message}</AlertDescription>
        </Alert>
      )}
      <Button type="submit" disabled={save.isPending || mistake.trim().length < 10 || action.trim().length < 10}>
        {save.isPending ? "Saving…" : evaluation.conclusion ? "Save changes" : "Save and show the report"}
      </Button>
    </form>
  );
}
