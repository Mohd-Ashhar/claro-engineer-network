import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { BudgetMeter } from "./budget-meter";

it("states the figures in Indian format", () => {
  render(
    <BudgetMeter
      budget={{ total_limit: "50000.00", committed: "10000.00", remaining: "40000.00", proposed: "5000.00", spent: "0" }}
    />,
  );
  expect(screen.getByText("₹50,000")).toBeInTheDocument();
  expect(screen.getByRole("img")).toHaveAccessibleName(/₹10,000 committed and ₹5,000 awaiting approval, of ₹50,000/);
});
