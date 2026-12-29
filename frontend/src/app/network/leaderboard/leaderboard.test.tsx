import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { Leaderboard } from "./leaderboard";

const api = vi.hoisted(() => vi.fn());
vi.mock("@/lib/api/client", () => ({ api, ApiError: class extends Error {} }));

const row = (rank: number, display_name: string, points: number) => ({
  rank,
  display_name,
  district: "Warangal",
  state: "Telangana",
  points,
  benefits: rank === 1 ? ["Joining kit"] : [],
});

it("shows ranks without signing in and filters by district", async () => {
  api.mockResolvedValue([row(1, "Ravi S", 100), row(2, "Sun Works", 50), row(2, "Sun Works", 50)]);
  render(
    <QueryClientProvider client={new QueryClient()}>
      <Leaderboard />
    </QueryClientProvider>,
  );
  const [, first, ...others] = await screen.findAllByRole("row");
  expect(within(first).getByText("Ravi S")).toBeInTheDocument();
  expect(within(first).getByText("Offers: Joining kit")).toBeInTheDocument();
  // Two members may have chosen the same name.
  expect(others).toHaveLength(2);
  expect(screen.getByText(/Offers apply once Claro has confirmed/)).toBeInTheDocument();

  api.mockResolvedValue([]);
  fireEvent.change(screen.getByLabelText("District"), { target: { value: "Hanamkonda" } });
  expect(await screen.findByText("No members in Hanamkonda yet")).toBeInTheDocument();
  await waitFor(() => expect(api).toHaveBeenLastCalledWith("/leaderboard?district=Hanamkonda", { anonymous: true }));
});
