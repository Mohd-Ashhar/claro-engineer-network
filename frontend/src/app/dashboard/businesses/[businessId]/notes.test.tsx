import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { Notes } from "./notes";

const api = vi.hoisted(() => vi.fn());
vi.mock("@/lib/api/client", () => ({ api }));

it("saves a note, and keeps the text when the server refuses it", async () => {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <Notes businessId="b1" notes={[{ id: "n1", author: "Asha", note: "Seen on site", created_at: "2026-12-29" }]} />
    </QueryClientProvider>,
  );
  expect(screen.getByText("Seen on site")).toBeInTheDocument();
  const [field, save] = [screen.getByLabelText("Add a note"), screen.getByRole("button", { name: "Save note" })];
  expect(save).toBeDisabled();

  api.mockRejectedValueOnce(new Error("Remove the contact details."));
  fireEvent.change(field, { target: { value: "  Call them  " } });
  fireEvent.click(save);
  expect(await screen.findByText("Remove the contact details.")).toBeInTheDocument();
  expect(field).toHaveValue("  Call them  ");

  api.mockResolvedValueOnce(null);
  fireEvent.click(save);
  await waitFor(() => expect(field).toHaveValue(""));
  expect(api).toHaveBeenLastCalledWith("/businesses/b1/notes", { method: "POST", body: { note: "Call them" } });
});
