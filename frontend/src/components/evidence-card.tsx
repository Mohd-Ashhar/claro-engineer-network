import { ExternalLink } from "lucide-react";
import { TONES } from "@/components/status-badge";
import { Badge } from "@/components/ui/badge";
import type { Schemas } from "@/lib/api/client";
import { formatDate, humanize } from "@/lib/format";
import { label } from "@/lib/labels";

type Evidence = Schemas["Evidence"];
type Judgment = { text: string; tone: keyof typeof TONES };

export const AUTHENTICITY: Record<string, Judgment> = {
  official: { text: "Official source", tone: "good" },
  first_party: { text: "The business itself", tone: "good" },
  independent_media: { text: "Independent news", tone: "good" },
  directory: { text: "Directory listing", tone: "warn" },
  unverified: { text: "Unconfirmed source", tone: "warn" },
};
export const GROUNDING: Record<string, Judgment> = {
  grounded: { text: "Stated in the text", tone: "good" },
  partial: { text: "Partly stated", tone: "warn" },
};
export const FRESHNESS: Record<string, Judgment> = {
  under_1_year: { text: "Under 1 year old", tone: "good" },
  "1_to_2_years": { text: "1 to 2 years old", tone: "good" },
  "2_to_3_years": { text: "2 to 3 years old", tone: "warn" },
  older: { text: "Over 3 years old", tone: "bad" },
  undated: { text: "No date given", tone: "neutral" },
};

const DATE_BASIS: Record<string, string> = {
  page_metadata: "the page's own data",
  stated_in_text: "the quoted words",
};

/** One claim with the words that support it. The three judgments are shown separately and never combined. */
export function EvidenceCard({ evidence, number }: { evidence: Evidence; number?: number }) {
  const judgments = [
    ["Who says it", AUTHENTICITY[evidence.authenticity], evidence.authenticity_basis],
    ["Does it say so", GROUNDING[evidence.grounding], evidence.grounding_basis],
    ["How old", FRESHNESS[evidence.freshness], ageBasis(evidence)],
  ] as const;
  return (
    <article
      id={`evidence-${evidence.id}`}
      className="scroll-mt-6 space-y-3 rounded-lg border bg-card p-4 target:ring-2 target:ring-primary"
    >
      <div className="flex flex-wrap items-center gap-2 text-sm">
        {number !== undefined && <span className="text-muted-foreground tabular-nums">{number}</span>}
        <p className="font-medium">{claimText(evidence)}</p>
        {evidence.status === "contradicts" && (
          <Badge variant="outline" className={TONES.bad}>
            Counts against it
          </Badge>
        )}
      </div>
      <blockquote className="border-l-2 pl-3 text-sm break-words whitespace-pre-line text-muted-foreground">
        {evidence.excerpt}
      </blockquote>
      <p className="text-sm">
        <a
          href={evidence.source_url}
          target="_blank"
          rel="noopener noreferrer nofollow"
          className="inline-flex items-center gap-1 font-medium text-primary hover:underline"
        >
          {evidence.source_name}
          <ExternalLink className="size-3.5" aria-hidden />
          <span className="sr-only">(opens in a new tab)</span>
        </a>
        <span className="text-muted-foreground">
          {" · "}
          {evidence.access_mode === "fetched" ? "page read" : "search summary only, page not read"}{" "}
          {formatDate(evidence.retrieved_at)}
        </span>
      </p>
      <dl className="grid gap-3 border-t pt-3 sm:grid-cols-3">
        {judgments.map(([question, judgment, basis]) => (
          <div key={question} className="space-y-1 text-xs">
            <dt className="text-muted-foreground">{question}</dt>
            <dd className="space-y-1">
              <Badge variant="outline" className={TONES[judgment?.tone ?? "neutral"]}>
                {judgment?.text ?? "Unknown"}
              </Badge>
              <p className="text-muted-foreground">{basis}</p>
            </dd>
          </div>
        ))}
      </dl>
    </article>
  );
}

function ageBasis({ evidence_date, date_basis }: Evidence) {
  if (!evidence_date) return "The source gives no date of its own.";
  return `Dated ${formatDate(evidence_date)}, from ${DATE_BASIS[date_basis] ?? "the document itself"}.`;
}

function claimText({ claim_type, claim_value: value }: Evidence) {
  switch (claim_type) {
    case "business_identity":
      return `Is called ${value.name}`;
    case "solar_services": {
      const services = Array.isArray(value.services) ? value.services : [];
      return services.length ? `Offers ${services.map((s) => humanize(s).toLowerCase()).join(", ")}` : "Does solar work";
    }
    case "geographic_presence": {
      const place = value.town === value.district ? value.town : `${value.town}, ${value.district} district`;
      return `${humanize(String(value.relation))} ${place}`;
    }
    case "vendor_empanelment":
      return value.registration ? `Registered as ${value.registration}` : "Is on an official list";
    default:
      return label(claim_type);
  }
}
