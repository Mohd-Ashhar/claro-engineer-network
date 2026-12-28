"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { PageHeader } from "@/components/dashboard-shell";
import { ExecutionLogTable } from "@/components/execution-log-table";
import { FormField } from "@/components/form-field";
import { Pagination } from "@/components/pagination";
import { QueryState } from "@/components/query-state";
import { Button } from "@/components/ui/button";
import { NativeSelect } from "@/components/ui/native-select";
import { api, apiPage, type Schemas } from "@/lib/api/client";
import { formatDateTime, humanize } from "@/lib/format";
import { usePermissions } from "@/lib/session";

export default function LogsPage() {
  const [page, setPage] = useState(1);
  const [status, setStatus] = useState("");
  const query = useQuery({
    queryKey: ["logs", page, status],
    queryFn: () =>
      apiPage<Schemas["ExecutionLog"][]>(`/system/logs?page=${page}&limit=50${status && `&status=${status}`}`),
    placeholderData: keepPreviousData,
    refetchInterval: 10_000,
  });
  return (
    <>
      <PageHeader title="Execution logs" description="Every workflow step and model call, with its time and cost." />
      <StuckEvents />
      <div className="max-w-44">
        <FormField id="status" label="Status">
          <NativeSelect
            id="status"
            value={status}
            onChange={(e) => {
              setStatus(e.target.value);
              setPage(1);
            }}
          >
            <option value="">All</option>
            {["started", "succeeded", "failed"].map((s) => (
              <option key={s} value={s}>
                {humanize(s)}
              </option>
            ))}
          </NativeSelect>
        </FormField>
      </div>
      <QueryState query={query} rows={8}>
        {({ data, meta }) => (
          <div className="space-y-4">
            <ExecutionLogTable logs={data} showRun />
            <Pagination meta={meta} onPage={setPage} />
          </div>
        )}
      </QueryState>
    </>
  );
}

/** Shown only when a workflow event has used up its retries. */
function StuckEvents() {
  const { isAdmin } = usePermissions();
  const queryClient = useQueryClient();
  const query = useQuery({
    queryKey: ["outbox", "dead"],
    queryFn: () => api<Schemas["OutboxEvent"][]>("/system/outbox?status=dead"),
    refetchInterval: 30_000,
  });
  const retry = useMutation({
    mutationFn: (id: number) => api(`/system/outbox/${id}/retry`, { method: "POST" }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["outbox"] }),
    onError: (error) => toast.error(error.message),
  });
  if (!query.data?.length) return null;
  return (
    <section className="rounded-lg border border-red-200 bg-red-50 p-4">
      <h2 className="font-medium text-red-900">Events that could not be delivered</h2>
      <ul className="mt-2 space-y-2 text-sm">
        {query.data.map((event) => (
          <li key={event.id} className="flex flex-wrap items-center justify-between gap-3">
            <span>
              {humanize(event.event_type)}, {formatDateTime(event.created_at)}, {event.attempts} attempts.{" "}
              {event.last_error}
            </span>
            {isAdmin && (
              <Button size="sm" variant="outline" disabled={retry.isPending} onClick={() => retry.mutate(event.id)}>
                Retry
              </Button>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
