import { Score } from "@/components/score";
import type { Schemas } from "@/lib/api/client";
import { cn } from "@/lib/utils";

export const DIMENSIONS: Record<string, string> = {
  identity: "Identity",
  solar: "Solar work",
  location: "Location",
  recency: "How recent",
  corroboration: "Independent sources",
  operations: "Signs of activity",
  solar_services: "Solar services",
  coverage: "Area covered",
  capability: "Installation and maintenance",
  readiness: "Ready to work",
  goal_match: "Match with the goal",
};
const BAR = { evidenced: "bg-emerald-600", unknown: "bg-muted-foreground", negative: "bg-red-600" } as const;

/** Every dimension of one score: the points, the reason and links to the evidence cards behind it. */
export function ScoreBreakdown({
  title,
  about,
  score,
  lines,
  numbers,
}: {
  title: string;
  about: string;
  score: string;
  lines: Schemas["ScoreLine"][];
  /** The number shown on each evidence card. */
  numbers: Map<string, number>;
}) {
  return (
    <section className="rounded-lg border bg-card">
      <div className="flex items-start justify-between gap-4 border-b px-4 py-3">
        <div>
          <h3 className="text-sm font-medium">{title}</h3>
          <p className="text-xs text-muted-foreground">{about}</p>
        </div>
        <Score value={score} name={title} />
      </div>
      <ul className="divide-y">
        {lines.map((line) => (
          <li key={line.dimension} className="space-y-1.5 px-4 py-3 text-sm">
            <div className="flex justify-between gap-4">
              <span className="font-medium">{DIMENSIONS[line.dimension] ?? line.dimension}</span>
              <span className="tabular-nums">
                {line.points} of {line.maximum}
              </span>
            </div>
            <div className="h-1.5 rounded-full bg-muted" aria-hidden>
              <div
                className={cn("h-full rounded-full", BAR[line.basis])}
                style={{ width: `${(line.points / line.maximum) * 100}%` }}
              />
            </div>
            <p className="text-muted-foreground">
              {line.basis === "negative" && <span className="font-medium text-red-800">Evidence against it. </span>}
              {line.basis === "unknown" && <span className="font-medium">Unknown. </span>}
              {line.reason}
            </p>
            <EvidenceLinks ids={line.evidence_ids} numbers={numbers} />
          </li>
        ))}
      </ul>
    </section>
  );
}

export function EvidenceLinks({ ids, numbers }: { ids: string[]; numbers: Map<string, number> }) {
  const shown = ids
    .map((id) => [id, numbers.get(id)] as const)
    .filter((entry): entry is readonly [string, number] => entry[1] !== undefined)
    .sort((a, b) => a[1] - b[1]);
  if (shown.length === 0) return null;
  return (
    <p className="flex flex-wrap gap-x-2 text-xs text-muted-foreground">
      Evidence
      {shown.map(([id, number]) => (
        <a key={id} href={`#evidence-${id}`} className="font-medium text-primary hover:underline">
          {number}
        </a>
      ))}
    </p>
  );
}
