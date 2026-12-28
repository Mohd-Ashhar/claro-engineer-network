import { Suspense } from "react";
import { PageHeader } from "@/components/dashboard-shell";
import { BusinessList } from "./business-list";

export const metadata = { title: "Businesses" };

export default function BusinessesPage() {
  return (
    <>
      <PageHeader
        title="Businesses"
        description="Every business found in or serving Warangal and Hanamkonda, with the sources that show it."
      />
      <Suspense>
        <BusinessList />
      </Suspense>
    </>
  );
}
