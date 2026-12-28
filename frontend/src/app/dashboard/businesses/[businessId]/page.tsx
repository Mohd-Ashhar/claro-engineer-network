"use client";

import { useQuery } from "@tanstack/react-query";
import { ExternalLink } from "lucide-react";
import Link from "next/link";
import { use, useMemo } from "react";
import { PageHeader } from "@/components/dashboard-shell";
import { EvidenceCard } from "@/components/evidence-card";
import { EmptyState, QueryState } from "@/components/query-state";
import { Score } from "@/components/score";
import { StatusBadge } from "@/components/status-badge";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { api, type Schemas } from "@/lib/api/client";
import { formatDate, humanize } from "@/lib/format";
import { label } from "@/lib/labels";
import { Notes } from "./notes";
import { VerificationResult } from "./verification-result";

type Business = Schemas["BusinessDetail"];
type Evidence = Schemas["Evidence"];

const CLAIM_ORDER = [
  "business_identity",
  "vendor_empanelment",
  "geographic_presence",
  "solar_services",
  "operational_activity",
  "experience",
];

export default function BusinessPage({ params }: PageProps<"/dashboard/businesses/[businessId]">) {
  const { businessId } = use(params);
  const query = useQuery({
    queryKey: ["business", businessId],
    queryFn: () => api<Business>(`/businesses/${businessId}`),
  });
  return <QueryState query={query}>{(business) => <BusinessView business={business} />}</QueryState>;
}

function BusinessView({ business }: { business: Business }) {
  const evidence = useQuery({
    queryKey: ["evidence", business.id],
    queryFn: () => api<Evidence[]>(`/businesses/${business.id}/evidence`),
  });
  const results = useQuery({
    queryKey: ["verification", business.id],
    queryFn: () => api<Schemas["Verification"][]>(`/businesses/${business.id}/verification`),
  });
  const items = useMemo(() => inOrder(evidence.data ?? []), [evidence.data]);
  const numbers = useMemo(() => new Map(items.map((e, index) => [e.id, index + 1])), [items]);
  return (
    <>
      <PageHeader
        title={business.name}
        description={
          <span className="flex flex-wrap items-center gap-2">
            <StatusBadge status={business.verification_status} />
            {label(business.business_type)} · {label(business.area_match)}
          </span>
        }
        actions={
          <Link href="/dashboard/businesses" className="text-sm font-medium text-primary hover:underline">
            All businesses
          </Link>
        }
      />
      {business.possible_duplicate && (
        <Alert>
          <AlertTitle>This may be the same as another business</AlertTitle>
          <AlertDescription>
            The system was not sure enough to join the records.{" "}
            {business.runs[0] && (
              <Link href={`/dashboard/research/${business.runs[0].run_id}#duplicates`} className="font-medium underline">
                Compare them on the research run
              </Link>
            )}
          </AlertDescription>
        </Alert>
      )}
      <div className="grid items-start gap-6 lg:grid-cols-[18rem_minmax(0,1fr)]">
        <Overview business={business} />
        <section className="min-w-0 space-y-6">
          <QueryState query={results}>{(data) => <VerificationResult results={data} numbers={numbers} />}</QueryState>
          <QueryState query={evidence}>{() => <EvidenceByClaim items={items} numbers={numbers} />}</QueryState>
          <Notes businessId={business.id} notes={business.notes} />
        </section>
      </div>
    </>
  );
}

function Overview({ business }: { business: Business }) {
  return (
    <aside className="order-last space-y-6 lg:order-none">
      <Panel title="Scores">
        <Fact name="Evidence trust">
          <Score value={business.evidence_trust_score} name="Trust score" />
        </Fact>
        <Fact name="Partnership fit">
          <Score value={business.partnership_fit_score} name="Fit score" />
        </Fact>
        <Fact name="Last verified">{formatDate(business.last_verified_at)}</Fact>
      </Panel>
      <Panel title="Overview">
        <Fact name="Services">{business.services.map((s) => humanize(s)).join(", ") || "Not stated"}</Fact>
        <Fact name="Website">
          {business.website_url ? (
            <a
              href={business.website_url}
              target="_blank"
              rel="noopener noreferrer nofollow"
              className="inline-flex items-center gap-1 break-all text-primary hover:underline"
            >
              {new URL(business.website_url).hostname}
              <ExternalLink className="size-3.5 shrink-0" aria-hidden />
              <span className="sr-only">(opens in a new tab)</span>
            </a>
          ) : (
            "None found"
          )}
        </Fact>
        {business.identifiers.map((i) => (
          <Fact key={`${i.identifier_type}${i.value}`} name={label(i.identifier_type)}>
            {i.value}
          </Fact>
        ))}
        {business.merged_names.length > 0 && (
          <Fact name="Also found as">
            {business.merged_names.map((name, index) => (
              <span key={name} className="block">
                {name}
                {index < business.merged_names.length - 1 && ";"}
              </span>
            ))}
          </Fact>
        )}
      </Panel>
      <Panel title="Locations">
        {business.locations.map((place, index) => (
          <Fact key={index} name={LOCATION_KINDS[place.location_type] ?? humanize(place.location_type)}>
            {[place.town, place.district !== place.town && place.district, place.pin_code].filter(Boolean).join(", ")}
          </Fact>
        ))}
      </Panel>
      <Panel title="Found by">
        {business.runs.map((run) => (
          <Fact key={run.run_id} name={formatDate(run.created_at)}>
            <Link href={`/dashboard/research/${run.run_id}`} className="hover:underline">
              {run.goal}
            </Link>
            <span className="block text-xs text-muted-foreground">
              {label(run.discovered_via)}
              {run.is_new ? ", first time seen" : ", already known"}
            </span>
            {run.selection_reason && (
              <span className="block text-xs text-muted-foreground">Checked in depth: {run.selection_reason}</span>
            )}
          </Fact>
        ))}
      </Panel>
    </aside>
  );
}

const LOCATION_KINDS: Record<string, string> = {
  registered_office: "Registered office",
  branch: "Branch",
  service_area: "Serves",
  unknown: "Office",
};

function Panel({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="rounded-lg border bg-card">
      <h2 className="border-b px-4 py-3 text-sm font-medium">{title}</h2>
      <dl className="space-y-3 px-4 py-3 text-sm">{children}</dl>
    </section>
  );
}

function Fact({ name, children }: { name: string; children: React.ReactNode }) {
  return (
    <div>
      <dt className="text-xs text-muted-foreground">{name}</dt>
      <dd>{children}</dd>
    </div>
  );
}

/** Grouped by claim, so that the numbers on the cards run from top to bottom. */
const inOrder = (items: Evidence[]) =>
  items.toSorted((a, b) => CLAIM_ORDER.indexOf(a.claim_type) - CLAIM_ORDER.indexOf(b.claim_type));

function EvidenceByClaim({ items, numbers }: { items: Evidence[]; numbers: Map<string, number> }) {
  if (items.length === 0) return <EmptyState title="No evidence is stored for this business" />;
  const types = [...new Set(items.map((e) => e.claim_type))];
  const sources = new Set(items.map((e) => e.source_url)).size;
  return (
    <>
      <div>
        <h2 className="font-medium">Evidence</h2>
        <p className="text-sm text-muted-foreground">
          {items.length} {items.length === 1 ? "claim" : "claims"} from {sources} {sources === 1 ? "source" : "sources"}.
          Each quote is copied word for word from its source.
        </p>
      </div>
      {types.map((type) => (
        <section key={type} className="space-y-3">
          <h3 className="text-sm font-medium text-muted-foreground">{label(type)}</h3>
          {items
            .filter((e) => e.claim_type === type)
            .map((e) => (
              <EvidenceCard key={e.id} evidence={e} number={numbers.get(e.id)} />
            ))}
        </section>
      ))}
    </>
  );
}
