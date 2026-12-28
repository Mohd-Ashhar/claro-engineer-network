import type { Schemas } from "@/lib/api/client";
import { formatRupees } from "@/lib/format";

export function BudgetMeter({ budget }: { budget: Schemas["BudgetStatus"] }) {
  const limit = Number(budget.total_limit);
  const committed = limit ? (Number(budget.committed) / limit) * 100 : 0;
  const proposed = limit ? Math.min((Number(budget.proposed) / limit) * 100, 100 - committed) : 0;
  return (
    <div className="space-y-3">
      <div
        className="flex h-2.5 overflow-hidden rounded-full bg-muted"
        role="img"
        aria-label={`${formatRupees(budget.committed)} committed and ${formatRupees(budget.proposed)} awaiting approval, of ${formatRupees(limit)}`}
      >
        <div className="bg-primary" style={{ width: `${committed}%` }} />
        <div className="bg-primary/35" style={{ width: `${proposed}%` }} />
      </div>
      <dl className="flex flex-wrap gap-x-8 gap-y-2 text-sm">
        {(
          [
            ["Committed", budget.committed],
            ["Awaiting approval", budget.proposed],
            ["Remaining", budget.remaining],
            ["Spent", budget.spent],
            ["Limit", budget.total_limit],
          ] as const
        ).map(([label, value]) => (
          <div key={label}>
            <dt className="text-xs text-muted-foreground">{label}</dt>
            <dd className="font-medium tabular-nums">{formatRupees(value)}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}
