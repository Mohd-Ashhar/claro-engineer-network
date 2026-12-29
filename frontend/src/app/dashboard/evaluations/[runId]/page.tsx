"use client";

import { useQuery } from "@tanstack/react-query";
import { use } from "react";
import { QueryState } from "@/components/query-state";
import { api, type Schemas } from "@/lib/api/client";
import { EvaluationView } from "./evaluation-view";

export default function EvaluationPage({ params }: PageProps<"/dashboard/evaluations/[runId]">) {
  const { runId } = use(params);
  const query = useQuery({
    queryKey: ["evaluation", runId],
    queryFn: () => api<Schemas["EvaluationDetail"]>(`/evaluations/${runId}`),
    // Several people may share the work.
    refetchInterval: 30_000,
  });
  return <QueryState query={query}>{(evaluation) => <EvaluationView evaluation={evaluation} />}</QueryState>;
}
