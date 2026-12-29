import type { Metadata } from "next";
import { JoinView } from "./join-view";

export const metadata: Metadata = {
  title: "Join the partner network",
  description: "Registration for solar installation partners in Warangal and Hanamkonda.",
};

export default async function JoinPage({ params }: PageProps<"/join/[token]">) {
  const { token } = await params;
  return <JoinView token={token} />;
}
