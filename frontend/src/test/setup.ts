import "@testing-library/jest-dom/vitest";
import { cleanup, configure } from "@testing-library/react";
import { afterEach } from "vitest";

// On a busy computer an answer can take longer than the usual second.
configure({ asyncUtilTimeout: 5_000 });
afterEach(cleanup);
