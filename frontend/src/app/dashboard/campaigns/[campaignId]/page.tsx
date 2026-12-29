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
    // The workflow opens the page of an approved campaign. Other campaigns change what is left of the budget.
    refetchInterval: ({ state: { data } }) => (data?.status === "approved" && !data.registration_link ? 2_000 : 30_000),
  });
  return <QueryState query={query}>{(campaign) => <CampaignView campaign={campaign} />}</QueryState>;
}
