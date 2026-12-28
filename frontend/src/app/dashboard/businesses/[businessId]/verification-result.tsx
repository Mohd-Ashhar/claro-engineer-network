import Link from "next/link";
import { EvidenceLinks, ScoreBreakdown } from "@/components/score-breakdown";
import { StatusBadge } from "@/components/status-badge";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import type { Schemas } from "@/lib/api/client";
import { formatDate, formatDateTime } from "@/lib/format";
import { label } from "@/lib/labels";

type Verification = Schemas["Verification"];

/** The newest result in full, then the earlier ones. */
export function VerificationResult({ results, numbers }: { results: Verification[]; numbers: Map<string, number> }) {
  const [latest, ...earlier] = results;
  if (!latest) {
    return (
      <Alert>
        <AlertTitle>Not checked in depth</AlertTitle>
        <AlertDescription>
          Each research run checks a selection of the businesses it finds. This one has no score yet.
        </AlertDescription>
      </Alert>
    );
  }
  // A material mismatch is the reason for the status, and it is listed right below.
  const explained = latest.mismatches.some((m) => m.description === latest.status_reason);
  return (
    <section className="space-y-4">
      <div className="space-y-3 rounded-lg border bg-card p-4 text-sm">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="font-medium">Verification</h2>
          <StatusBadge status={latest.status} />
          <span className="text-muted-foreground">checked {formatDateTime(latest.verified_at)}</span>
        </div>
        {!explained && <p>{latest.status_reason}</p>}
        {latest.recommendation && (
          <p>
            <span className="font-medium">What to do: </span>
            {latest.recommendation}
          </p>
        )}
        <p className="text-xs text-muted-foreground">
          Points come from fixed rules (version {latest.scoring_version}), not from the AI. The two scores are never
          combined.
        </p>
      </div>
      {latest.mismatches.length > 0 && <Mismatches items={latest.mismatches} numbers={numbers} />}
      <div className="grid items-start gap-4 xl:grid-cols-2">
        <ScoreBreakdown
          title="Evidence trust"
          about="How well the sources support what is known."
          score={latest.evidence_trust_score}
          lines={latest.trust_breakdown}
          numbers={numbers}
        />
        <ScoreBreakdown
          title="Partnership fit"
          about="How well the business suits the goal."
          score={latest.partnership_fit_score}
          lines={latest.fit_breakdown}
          numbers={numbers}
        />
      </div>
      {latest.missing_evidence.length > 0 && (
        <div className="rounded-lg border bg-card p-4 text-sm">
          <h3 className="font-medium">Not found</h3>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-muted-foreground">
            {latest.missing_evidence.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </div>
      )}
      {earlier.length > 0 && <Earlier results={earlier} />}
    </section>
  );
}

function Mismatches({ items, numbers }: { items: Schemas["Mismatch"][]; numbers: Map<string, number> }) {
  return (
    <div className="rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm text-amber-950">
      <h3 className="font-medium">Does not add up</h3>
      <ul className="mt-2 space-y-3">
        {items.map((item) => (
          <li key={item.description} className="space-y-1">
            <p className="font-medium">
              {label(item.kind)}
              {!item.material && " (possible, does not change the result)"}
            </p>
            <p className="break-words">{item.description}</p>
            <EvidenceLinks ids={item.evidence_ids} numbers={numbers} />
          </li>
        ))}
      </ul>
    </div>
  );
}

function Earlier({ results }: { results: Verification[] }) {
  return (
    <div className="rounded-lg border bg-card p-4 text-sm">
      <h3 className="font-medium">Earlier results</h3>
      <ul className="mt-2 divide-y">
        {results.map((result) => (
          <li key={result.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2">
            <Link href={`/dashboard/research/${result.run_id}`} className="hover:underline">
              {formatDate(result.verified_at)}
            </Link>
            <StatusBadge status={result.status} />
            <span className="text-muted-foreground tabular-nums">
              Trust {Number(result.evidence_trust_score)}, fit {Number(result.partnership_fit_score)}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
