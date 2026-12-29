import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import type { Schemas } from "@/lib/api/client";
import { Retention } from "./retention";

type Run = Schemas["RunDetail"];
const api = vi.hoisted(() => vi.fn());
const role = vi.hoisted(() => ({ isAdmin: true }));
vi.mock("@/lib/api/client", () => ({ api }));
vi.mock("@/lib/session", () => ({ usePermissions: () => role }));

const review = {
  reviewed_at: "2026-12-29T06:00:00Z",
  reviewed_by: "Test Admin",
  delete_after: "2027-01-28T06:00:00Z",
  deleted_at: null,
};

function show(change: Partial<Run> = {}) {
  const run = { id: "r1", status: "completed", review: null, ...change } as unknown as Run;
  const { container } = render(
    <QueryClientProvider client={new QueryClient()}>
      <Retention run={run} />
    </QueryClientProvider>,
  );
  return container;
}

beforeEach(() => {
  role.isAdmin = true;
  api.mockReset();
  api.mockResolvedValue({ id: "r1" });
});

it("says what will be deleted before an admin marks the research as reviewed", async () => {
  show();
  fireEvent.click(screen.getByRole("button", { name: "Mark as reviewed" }));
  const dialog = await screen.findByRole("dialog");
  expect(dialog).toHaveTextContent("In 30 days the app deletes its sources, evidence");
  expect(dialog).toHaveTextContent("everyone who registered");
  expect(api).not.toHaveBeenCalled();
  fireEvent.click(within(dialog).getByRole("button", { name: "Mark as reviewed" }));
  await waitFor(() => expect(api).toHaveBeenCalledWith("/runs/r1/mark-reviewed", { method: "POST" }));
});

it("keeps the dialog open with the reason if the server refuses", async () => {
  api.mockRejectedValue(new Error("A campaign still waits for a decision."));
  show();
  fireEvent.click(screen.getByRole("button", { name: "Mark as reviewed" }));
  const dialog = await screen.findByRole("dialog");
  fireEvent.click(within(dialog).getByRole("button", { name: "Mark as reviewed" }));
  expect(await within(dialog).findByRole("alert")).toHaveTextContent("A campaign still waits for a decision.");
});

it("shows the date to everyone and lets an admin take it back", async () => {
  show({ review } as Partial<Run>);
  expect(screen.getByRole("heading")).toHaveTextContent(/will be deleted on 28 Jan 2027/);
  fireEvent.click(screen.getByRole("button", { name: "Keep the data" }));
  await waitFor(() => expect(api).toHaveBeenCalledWith("/runs/r1/undo-review", { method: "POST" }));
});

it("offers other people no way to change it", () => {
  role.isAdmin = false;
  expect(show()).toBeEmptyDOMElement();
  show({ review } as Partial<Run>);
  expect(screen.getByText(/will be deleted on/)).toBeInTheDocument();
  expect(screen.queryByRole("button")).not.toBeInTheDocument();
});

it("cannot be closed while the research is still running", () => {
  expect(show({ status: "running" } as Partial<Run>)).toBeEmptyDOMElement();
});

it("says what is left after the deletion", () => {
  show({ review: { ...review, deleted_at: "2027-01-28T07:00:00Z" } } as Partial<Run>);
  expect(screen.getByRole("heading")).toHaveTextContent(/was deleted on 28 Jan 2027/);
  expect(screen.queryByRole("button")).not.toBeInTheDocument();
});
