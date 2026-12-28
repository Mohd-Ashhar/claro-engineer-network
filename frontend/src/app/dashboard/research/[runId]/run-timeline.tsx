import { Check, Circle, Hourglass, LoaderCircle, X } from "lucide-react";
import type { Schemas } from "@/lib/api/client";
import { formatDuration } from "@/lib/format";
import { cn } from "@/lib/utils";

const LOOK = {
  pending: { icon: Circle, text: "Not started", tone: "text-muted-foreground" },
  running: { icon: LoaderCircle, text: "Running", tone: "text-sky-700" },
  waiting: { icon: Hourglass, text: "Waiting for a person", tone: "text-amber-700" },
  done: { icon: Check, text: "Done", tone: "text-emerald-700" },
  failed: { icon: X, text: "Failed", tone: "text-destructive" },
} as const;

/** Every state here comes from a logged event. Nothing is estimated. */
export function RunTimeline({ stages }: { stages: Schemas["Stage"][] }) {
  return (
    <section className="rounded-lg border bg-card">
      <h2 className="border-b px-4 py-3 text-sm font-medium">Progress</h2>
      <ol className="space-y-4 px-4 py-4">
        {stages.map((stage) => {
          const { icon: Icon, text, tone } = LOOK[stage.state];
          return (
            <li key={stage.key} className="flex gap-3 text-sm">
              <Icon
                aria-hidden
                className={cn("mt-0.5 size-4 shrink-0", tone, stage.state === "running" && "animate-spin motion-reduce:animate-none")}
              />
              <div className="min-w-0">
                <p className={cn("font-medium", stage.state === "pending" && "text-muted-foreground")}>{stage.label}</p>
                <p className="text-xs text-muted-foreground">
                  {text}
                  {stage.state === "done" && stage.duration_ms !== null && ` in ${formatDuration(stage.duration_ms)}`}
                  {stage.failures > 0 && ` · ${stage.failures} failed ${stage.failures === 1 ? "attempt" : "attempts"}`}
                </p>
                {stage.state === "failed" && stage.error_message && (
                  <p className="mt-1 text-xs text-destructive">{stage.error_message}</p>
                )}
              </div>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
