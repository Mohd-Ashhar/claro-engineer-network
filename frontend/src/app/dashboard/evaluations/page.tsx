"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { PageHeader } from "@/components/dashboard-shell";
import { FormField } from "@/components/form-field";
import { EmptyState, QueryState } from "@/components/query-state";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { NativeSelect } from "@/components/ui/native-select";
import { Progress } from "@/components/ui/progress";
import { api, apiPage, type Schemas } from "@/lib/api/client";
import { formatDateTime } from "@/lib/format";
import { usePermissions } from "@/lib/session";

type Sample = Schemas["SampleListItem"];

export default function EvaluationsPage() {
  const { canOperate } = usePermissions();
  const query = useQuery({ queryKey: ["evaluations"], queryFn: () => api<Sample[]>("/evaluations") });
  return (
    <>
      <PageHeader
        title="Evaluations"
        description="People check a sample of what the AI produced. The figures in the report come only from their answers."
      />
      <QueryState query={query}>
        {(samples) => (
          <div className="space-y-6">
            {canOperate && <DrawSample samples={samples} />}
            {samples.length === 0 ? (
              <EmptyState title="No cases have been drawn yet" />
            ) : (
              <ul className="space-y-3">
                {samples.map((s) => (
                  <li key={s.run_id} className="space-y-2 rounded-lg border bg-card p-4">
                    <Link
                      href={`/dashboard/evaluations/${s.run_id}`}
                      className="font-medium text-primary hover:underline"
                    >
                      {s.goal}
                    </Link>
                    <Progress value={(s.assessed / s.cases) * 100} aria-label="Assessed cases" />
                    <p className="text-sm text-muted-foreground">
                      {s.assessed} of {s.cases} cases assessed · drawn {formatDateTime(s.drawn_at)}
                    </p>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </QueryState>
    </>
  );
}

function DrawSample({ samples }: { samples: Sample[] }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [chosen, setChosen] = useState("");
  const runs = useQuery({
    queryKey: ["runs", "for-evaluation"],
    queryFn: () => apiPage<Schemas["RunListItem"][]>("/runs?limit=100"),
  });
  const draw = useMutation({
    mutationFn: () => api<Schemas["EvaluationDetail"]>("/evaluations", { method: "POST", body: { run_id: chosen } }),
    onSuccess: (data) => {
      queryClient.setQueryData(["evaluation", data.run_id], data);
      void queryClient.invalidateQueries({ queryKey: ["evaluations"] });
      router.push(`/dashboard/evaluations/${data.run_id}`);
    },
  });
  const drawn = new Set(samples.map((s) => s.run_id));
  const open = (runs.data?.data ?? []).filter(
    (r) => (r.status === "completed" || r.status === "paused") && r.businesses_verified > 0 && !drawn.has(r.id),
  );
  if (open.length === 0) return null;
  return (
    <section className="space-y-3 rounded-lg border bg-card p-4">
      <h2 className="font-medium">Draw cases from finished research</h2>
      <p className="max-w-prose text-sm text-muted-foreground">
        Up to 30 cases are drawn at random, including weak results. They can be drawn only once for each research run.
      </p>
      <form
        className="flex flex-wrap items-end gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          draw.mutate();
        }}
      >
        <div className="min-w-0 flex-1">
          <FormField id="run" label="Research">
            <NativeSelect id="run" className="w-full" value={chosen} onChange={(e) => setChosen(e.target.value)}>
              <option value="">Choose</option>
              {open.map((r) => (
                <option key={r.id} value={r.id}>
                  {formatDateTime(r.created_at)}: {r.goal} ({r.businesses_verified} checked)
                </option>
              ))}
            </NativeSelect>
          </FormField>
        </div>
        <Button type="submit" disabled={!chosen || draw.isPending}>
          {draw.isPending ? "Drawing…" : "Draw cases"}
        </Button>
      </form>
      {draw.isError && (
        <Alert variant="destructive">
          <AlertDescription>{draw.error.message}</AlertDescription>
        </Alert>
      )}
    </section>
  );
}
