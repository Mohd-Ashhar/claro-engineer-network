"use client";

import { useQuery } from "@tanstack/react-query";
import { PageHeader } from "@/components/dashboard-shell";
import { QueryState } from "@/components/query-state";
import { api, type Schemas } from "@/lib/api/client";
import { GoalForm } from "./goal-form";

export default function NewResearchPage() {
  const options = useQuery({
    queryKey: ["goal-options"],
    queryFn: () => api<Schemas["GoalOptions"]>("/goals/options"),
    staleTime: Infinity,
  });
  return (
    <div className="max-w-2xl space-y-6">
      <PageHeader
        title="New research"
        description="Describe the partners you need. You will review the research plan before any searching starts."
      />
      <QueryState query={options}>{(data) => <GoalForm options={data} />}</QueryState>
    </div>
  );
}
