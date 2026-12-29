"use client";

import { useQuery } from "@tanstack/react-query";
import { use } from "react";
import { QueryState } from "@/components/query-state";
import { api, type Schemas } from "@/lib/api/client";
import { CampaignView } from "./campaign-view";

export default function CampaignPage({ params }: PageProps<"/dashboard/campaigns/[campaignId]">) {
  const { campaignId } = use(params);
  const query = useQuery({
    queryKey: ["campaign", campaignId],
    queryFn: () => api<Schemas["CampaignDetail"]>(`/campaigns/${campaignId}`),
    // Other campaigns change what is left of the budget.
    refetchInterval: 30_000,
  });
  return <QueryState query={query}>{(campaign) => <CampaignView campaign={campaign} />}</QueryState>;
}
