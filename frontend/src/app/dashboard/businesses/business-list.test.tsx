import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { BusinessList } from "./business-list";

const apiPage = vi.hoisted(() => vi.fn());
vi.mock("@/lib/api/client", () => ({ apiPage }));
// Next.js updates this hook when the address changes. The test reads the address instead.
vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams(window.location.search) }));

const business = {
  id: "b1",
  name: "Orbit Solar",
  business_type: "solar_epc",
  town: "Kazipet",
  area_match: "based_in",
  evidence_trust_score: null,
  partnership_fit_score: "82.00",
  verification_status: "unverified",
  sources: 3,
  possible_duplicate: true,
  last_verified_at: null,
};

function show(address = "") {
  window.history.replaceState(null, "", `/dashboard/businesses${address}`);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const list = (
    <QueryClientProvider client={client}>
      <BusinessList />
    </QueryClientProvider>
  );
  return render(list);
}

beforeEach(() => {
  apiPage.mockReset();
  apiPage.mockResolvedValue({ data: [business], meta: { page: 1, limit: 25, total: 60 } });
});

it("lists businesses without inventing a score", async () => {
  show();
  expect(await screen.findByRole("link", { name: "Orbit Solar" })).toHaveAttribute("href", "/dashboard/businesses/b1");
  expect(screen.getByText("Not scored")).toBeInTheDocument();
  expect(screen.getByLabelText("Fit score: 82 of 100")).toBeInTheDocument();
  expect(screen.getByText(/possible duplicate/)).toBeInTheDocument();
  expect(screen.getByText("60 businesses")).toBeInTheDocument();
});

it("keeps filters in the address and starts again at the first page", async () => {
  show("?district=Warangal&page=2");
  await screen.findByRole("link", { name: "Orbit Solar" });
  expect(apiPage).toHaveBeenCalledWith("/businesses?district=Warangal&page=2");
  fireEvent.change(screen.getByLabelText("Location"), { target: { value: "serves" } });
  expect(window.location.search).toBe("?district=Warangal&area_match=serves");
});

it("searches after a pause in typing", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  show();
  const box = await screen.findByLabelText("Name");
  fireEvent.change(box, { target: { value: "orb" } });
  fireEvent.change(box, { target: { value: "orbit" } });
  expect(window.location.search).toBe("");
  act(() => void vi.advanceTimersByTime(300));
  expect(window.location.search).toBe("?search=orbit");
  vi.useRealTimers();
});

it("tells an empty result from an empty database", async () => {
  apiPage.mockResolvedValue({ data: [], meta: { page: 1, limit: 25, total: 0 } });
  show("?search=zzz");
  await waitFor(() => expect(screen.getByText("No business matches these filters")).toBeInTheDocument());
});
