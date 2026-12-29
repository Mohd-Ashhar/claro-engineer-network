"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { PageHeader } from "@/components/dashboard-shell";
import { EmptyState, QueryState } from "@/components/query-state";
import { StatusBadge } from "@/components/status-badge";
import { api, type Schemas } from "@/lib/api/client";
import { OfferTable, ResponseFigures, ResponseTable } from "./responses";

export default function AnalyticsPage() {
  const query = useQuery({
    queryKey: ["analytics"],
    queryFn: () => api<Schemas["AnalyticsOverview"]>("/analytics"),
    refetchInterval: 30_000,
  });
  return (
    <>
      <PageHeader
        title="Analytics"
        description="What invited testers did, as they reported it. Nobody is tracked, and every figure is counted from recorded outcomes."
      />
      <QueryState query={query}>
        {(data) =>
          data.campaigns.length === 0 ? (
            <EmptyState title="No approved campaigns yet">
              Outcomes can be recorded once a campaign has been approved.
            </EmptyState>
          ) : (
            <div className="space-y-6">
              <ResponseFigures response={data.total} />
              <ResponseTable
                title="By campaign"
                rows={data.campaigns.map((c) => ({
                  key: c.campaign_id,
                  response: c.response,
                  name: (
                    <>
                      <Link href={`/dashboard/analytics/${c.campaign_id}`} className="font-medium text-primary hover:underline">
                        {c.campaign_name}
                      </Link>
                      <p className="text-xs text-muted-foreground">{c.segment_name}</p>
                      {c.status !== "approved" && <StatusBadge status={c.status} />}
                    </>
                  ),
                }))}
              />
              <ResponseTable
                title="By group of businesses"
                rows={data.segments.map((s) => ({
                  key: s.segment_key,
                  response: s.response,
                  name: (
                    <>
                      <p className="font-medium">{s.segment_name}</p>
                      <p className="text-xs text-muted-foreground">
                        {s.campaigns} {s.campaigns === 1 ? "campaign" : "campaigns"}
                      </p>
                    </>
                  ),
                }))}
              />
              <OfferTable offers={data.offers} />
            </div>
          )
        }
      </QueryState>
    </>
  );
}
