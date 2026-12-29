import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import type { Schemas } from "@/lib/api/client";
import { ExecutionLogTable } from "./execution-log-table";

it("writes out counts, lists and nothing for empty results", () => {
  const log = {
    id: "1",
    created_at: "2026-12-29T00:00:00Z",
    node_name: "source_extractor",
    agent_name: "scout",
    execution_status: "succeeded",
    attempt: 1,
    duration_ms: 20,
    input_tokens: 0,
    output_tokens: 0,
    estimated_cost: "0",
    input_summary: {},
    output_summary: { characters: 120, removed: { email: 2, phone: 1 }, problems: [], groups: ["a", "b"] },
  } as unknown as Schemas["ExecutionLog"];
  render(<ExecutionLogTable logs={[log]} />);
  expect(screen.getByText("Characters: 120 · Removed: email 2, phone 1 · Groups: a, b")).toBeInTheDocument();
});
