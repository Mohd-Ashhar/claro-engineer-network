import { Badge } from "@/components/ui/badge";
import { humanize } from "@/lib/format";
import { cn } from "@/lib/utils";

const TONES: Record<string, string> = {
  good: "border-emerald-200 bg-emerald-50 text-emerald-800",
  warn: "border-amber-200 bg-amber-50 text-amber-900",
  bad: "border-red-200 bg-red-50 text-red-800",
  info: "border-sky-200 bg-sky-50 text-sky-800",
  neutral: "border-border bg-muted text-foreground",
};

const TONE_BY_STATUS: Record<string, keyof typeof TONES> = {
  verified: "good",
  approved: "good",
  completed: "good",
  succeeded: "good",
  done: "good",
  partially_verified: "info",
  running: "info",
  started: "info",
  needs_review: "warn",
  needs_revision: "warn",
  pending_approval: "warn",
  paused: "warn",
  failed: "bad",
  rejected: "bad",
  dead: "bad",
};

export function StatusBadge({ status, className }: { status: string; className?: string }) {
  return (
    <Badge variant="outline" className={cn(TONES[TONE_BY_STATUS[status] ?? "neutral"], className)}>
      {humanize(status)}
    </Badge>
  );
}
