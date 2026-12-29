import type { Metadata } from "next";
import { Leaderboard } from "./leaderboard";

export const metadata: Metadata = {
  title: "Leaderboard",
  description: "Solar installation partners in Warangal and Hanamkonda.",
};

export default function LeaderboardPage() {
  return <Leaderboard />;
}
