import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";

import ErrorPage from "./ErrorPage";

const captureException = vi.fn();

vi.mock("@sentry/tanstackstart-react", () => ({
  captureException: (error: unknown) => captureException(error),
}));

vi.mock("@tanstack/react-router", () => ({
  Link: ({ to, children, ...props }: { to: string; children: ReactNode }) => (
    <a href={to} {...props}>
      {children}
    </a>
  ),
}));

beforeEach(() => captureException.mockClear());
afterEach(cleanup);

describe("ErrorPage", () => {
  it("shows the error message", () => {
    render(<ErrorPage error={new Error("Something broke")} />);

    expect(screen.getByText("Something broke")).toBeTruthy();
  });

  it("reports the error to Sentry once, not on every re-render", () => {
    const error = new Error("Something broke");
    const { rerender } = render(<ErrorPage error={error} />);
    rerender(<ErrorPage error={error} />);

    expect(captureException).toHaveBeenCalledOnce();
    expect(captureException).toHaveBeenCalledWith(error);
  });

  it("reports again when a different error is shown", () => {
    const { rerender } = render(<ErrorPage error={new Error("first")} />);
    rerender(<ErrorPage error={new Error("second")} />);

    expect(captureException).toHaveBeenCalledTimes(2);
  });

  it("falls back to a generic message for non-Error values", () => {
    render(<ErrorPage error="oops" />);

    expect(screen.queryByText("oops")).toBeNull();
    expect(captureException).toHaveBeenCalledWith("oops");
  });
});
