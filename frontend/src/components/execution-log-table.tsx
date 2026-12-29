import Link from "next/link";
import { EmptyState } from "@/components/query-state";
import { StatusBadge } from "@/components/status-badge";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import type { Schemas } from "@/lib/api/client";
import { formatDuration, formatLogTime, formatUsd, humanize } from "@/lib/format";
import { label } from "@/lib/labels";

type Log = Schemas["ExecutionLog"];

/** What a tool or model call was about. */
function subject({ input_summary: about }: Log) {
  const value = about.query ?? about.site ?? about.url ?? about.register;
  return typeof value === "string" ? value : null;
}

/** Results are numbers, texts, lists, or counts by name such as {"email": 2}. */
function readable(value: unknown): string {
  if (Array.isArray(value)) return value.map(readable).join(", ");
  if (value && typeof value === "object")
    return Object.entries(value)
      .map(([name, count]) => `${label(name).toLowerCase()} ${readable(count)}`)
      .join(", ");
  return String(value);
}

function detail(log: Log) {
  if (log.error_message) return log.error_message;
  if (log.output_summary.waiting_for) return "Waiting for a person";
  return Object.entries(log.output_summary)
    .map(([key, value]) => [label(key), readable(value)])
    .filter(([, value]) => value)
    .map(([key, value]) => `${key}: ${value}`)
    .join(" · ");
}

export function ExecutionLogTable({ logs, showRun = false }: { logs: Log[]; showRun?: boolean }) {
  if (logs.length === 0) return <EmptyState title="No log entries" />;
  return (
    <div className="rounded-lg border bg-card">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Time</TableHead>
            {showRun && <TableHead>Run</TableHead>}
            <TableHead>Step</TableHead>
            <TableHead>Status</TableHead>
            <TableHead className="text-right">Duration</TableHead>
            <TableHead className="text-right">Tokens</TableHead>
            <TableHead className="text-right">Cost</TableHead>
            <TableHead>Details</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {logs.map((log) => (
            <TableRow key={log.id} className="align-top">
              <TableCell className="whitespace-nowrap text-muted-foreground">{formatLogTime(log.created_at)}</TableCell>
              {showRun && (
                <TableCell>
                  {log.research_run_id && (
                    <Link href={`/dashboard/research/${log.research_run_id}`} className="font-mono text-xs hover:underline">
                      {log.research_run_id.slice(0, 8)}
                    </Link>
                  )}
                </TableCell>
              )}
              <TableCell>
                <p className="font-medium whitespace-nowrap">{humanize(log.node_name)}</p>
                <p className="text-xs whitespace-nowrap text-muted-foreground">
                  {humanize(log.agent_name)}
                  {log.tool_name && ` · ${log.model ?? log.tool_name}`}
                  {log.attempt > 1 && ` · attempt ${log.attempt}`}
                </p>
              </TableCell>
              <TableCell>
                <StatusBadge status={log.output_summary.waiting_for ? "paused" : log.execution_status} />
              </TableCell>
              <TableCell className="text-right tabular-nums">
                {log.duration_ms === null ? "–" : formatDuration(log.duration_ms)}
              </TableCell>
              <TableCell className="text-right tabular-nums">
                {(log.input_tokens + log.output_tokens).toLocaleString("en-IN")}
              </TableCell>
              <TableCell className="text-right tabular-nums">{formatUsd(log.estimated_cost)}</TableCell>
              <TableCell className="min-w-56 text-xs break-words whitespace-normal text-muted-foreground">
                {subject(log) && <p className="text-foreground">{subject(log)}</p>}
                {detail(log)}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}
