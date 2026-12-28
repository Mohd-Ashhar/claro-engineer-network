import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { DuplicateReview } from "./duplicate-review";

const api = vi.hoisted(() => vi.fn());
vi.mock("@/lib/api/client", () => ({ api }));

const side = { town: "Warangal", district: "Warangal", website_url: null, source_names: ["list.example"] };
const pair = {
  id: "d1",
  rule: "same_name_only",
  name_similarity: "100.00",
  signals: {},
  left: { ...side, id: "b1", name: "Orbit Solar" },
  right: { ...side, id: "b2", name: "Orbit Energies", website_url: "https://orbit.example/" },
};

it("explains the doubt and sends the person's answer", async () => {
  api.mockImplementation((path: string) => Promise.resolve(path.endsWith("/duplicates") ? [pair] : null));
  render(
    <QueryClientProvider client={new QueryClient()}>
      <DuplicateReview runId="r1" count={1} />
    </QueryClientProvider>,
  );
  expect(await screen.findByText("The names match, but nothing else confirms it.")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Orbit Energies" })).toHaveAttribute("href", "/dashboard/businesses/b2");
  fireEvent.click(screen.getByRole("button", { name: "Two businesses" }));
  await waitFor(() =>
    expect(api).toHaveBeenCalledWith("/duplicates/d1/resolve", { method: "POST", body: { same_business: false } }),
  );
});
