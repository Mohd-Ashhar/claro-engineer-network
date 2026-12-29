"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { StatusBadge } from "@/components/status-badge";
import { api, type Schemas } from "@/lib/api/client";
import { formatRupees } from "@/lib/format";

/** What the run wrote for each group. Shown as soon as the groups are formed. */
export function RunCampaigns({ run }: { run: Schemas["RunDetail"] }) {
  const step = (key: string) => run.stages.find((s) => s.key === key)?.state;
  const grouped = step("business_segmentation") === "done";
  const written = step("campaign_generation") === "done";
  const waiting = run.awaiting === "campaign_approval";
  const query = useQuery({
    queryKey: ["campaigns", "run", run.id, step("offer_validator")],
    queryFn: () => api<Schemas["CampaignListItem"][]>(`/campaigns?run_id=${run.id}`),
    enabled: grouped,
    refetchInterval: grouped && !written ? 3_000 : waiting ? 15_000 : false,
  });
  if (!grouped || !query.data) return null;
  const campaigns = query.data;
  if (!campaigns.length && !written) return null;
  return (
    <section className="space-y-3 rounded-lg border bg-card p-4">
      <div>
        <h2 className="text-sm font-medium">
          {campaigns.length} {campaigns.length === 1 ? "campaign" : "campaigns"} written
        </h2>
        <p className="text-sm text-muted-foreground">
          {campaigns.length
            ? "One for each group of businesses that passed the checks. A person has to approve each one."
            : "No business passed the checks, so there is nobody to invite."}
        </p>
      </div>
      {campaigns.length > 0 && (
        <ul className="divide-y rounded-md border">
          {campaigns.map((c) => (
            <li key={c.id} className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1 px-3 py-2 text-sm">
              <div className="min-w-0">
                <Link href={`/dashboard/campaigns/${c.id}`} className="font-medium hover:underline">
                  {c.campaign_name}
                </Link>
                <p className="text-xs text-muted-foreground">
                  {c.segment_name}, {c.audience_size} {c.audience_size === 1 ? "business" : "businesses"} ·{" "}
                  {formatRupees(c.proposed_budget)}
                </p>
              </div>
              <StatusBadge status={c.status} />
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
