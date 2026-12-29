import { Suspense } from "react";
import { PageHeader } from "@/components/dashboard-shell";
import { CampaignList } from "./campaign-list";

export const metadata = { title: "Campaigns" };

export default function CampaignsPage() {
  return (
    <>
      <PageHeader
        title="Campaigns"
        description="Invitations written for groups of checked businesses. Nothing is used before a person approves it."
      />
      <Suspense>
        <CampaignList />
      </Suspense>
    </>
  );
}
