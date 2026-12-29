"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { use } from "react";
import { PageHeader } from "@/components/dashboard-shell";
import { QueryState } from "@/components/query-state";
import { api, type Schemas } from "@/lib/api/client";
import { usePermissions } from "@/lib/session";
import { OfferTable, ResponseFigures } from "../responses";
import { Outcomes } from "./outcomes";
import { Recommendations } from "./recommendations";

export default function CampaignAnalyticsPage({ params }: PageProps<"/dashboard/analytics/[campaignId]">) {
  const { campaignId } = use(params);
  const { canOperate } = usePermissions();
  const query = useQuery({
    queryKey: ["analytics", campaignId],
    queryFn: () => api<Schemas["CampaignAnalytics"]>(`/campaigns/${campaignId}/analytics`),
    refetchInterval: 30_000,
  });
  return (
    <QueryState query={query}>
      {(data) => (
        <>
          <PageHeader
            title={data.campaign_name}
            description={
              <Link href={`/dashboard/campaigns/${data.campaign_id}`} className="text-primary hover:underline">
                Open the campaign
              </Link>
            }
          />
          <ResponseFigures response={data.response} />
          <Outcomes data={data} canOperate={canOperate} />
          <Recommendations campaignId={campaignId} canOperate={canOperate} />
          <OfferTable offers={data.offers} />
        </>
      )}
    </QueryState>
  );
}
