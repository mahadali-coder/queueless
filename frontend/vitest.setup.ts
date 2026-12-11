import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

// Without vitest globals, the page is not cleared between tests unless we ask.
afterEach(cleanup);
