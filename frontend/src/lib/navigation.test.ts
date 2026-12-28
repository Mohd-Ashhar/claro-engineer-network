import { expect, it } from "vitest";
import { safeNextPath } from "./navigation";

it.each([
  ["/dashboard/campaigns/12-ab", "/dashboard/campaigns/12-ab"],
  ["https://evil.test", "/dashboard"],
  ["//evil.test", "/dashboard"],
  ["/dashboard//evil.test/..", "/dashboard"],
  ["/login", "/dashboard"],
  [null, "/dashboard"],
])("redirects %s to %s", (input, expected) => expect(safeNextPath(input)).toBe(expected));
