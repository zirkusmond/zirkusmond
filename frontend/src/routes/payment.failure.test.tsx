import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";

const search: { paymentId?: string; eventShowId?: number } = {};

// Render the route component standalone: a plain <a> for Link and a stub
// createFileRoute that exposes the options plus a controllable useSearch.
vi.mock("@tanstack/react-router", () => ({
  createFileRoute: () => (options: object) => ({
    options,
    useSearch: () => search,
  }),
  Link: ({ to, children, ...props }: { to: string; children: ReactNode }) => (
    <a href={to} {...props}>
      {children}
    </a>
  ),
}));

const { Route } = await import("./payment.failure");
const PaymentFailure = (
  Route as unknown as { options: { component: () => ReactNode } }
).options.component;

afterEach(() => {
  cleanup();
  delete search.paymentId;
  delete search.eventShowId;
});

describe("/payment/failure", () => {
  it("renders without crashing (Button asChild needs a single child)", () => {
    render(<PaymentFailure />);

    const home = screen.getByRole("link", { name: /button_back_to_home/ });
    expect(home.getAttribute("href")).toBe("/");
    // The icon must be inside the link, not a sibling of it.
    expect(home.querySelector("svg")).not.toBeNull();
  });

  it("links back to the reservation form when the show is known", () => {
    search.eventShowId = 370;
    render(<PaymentFailure />);

    expect(
      screen
        .getByRole("link", { name: /page_payment_failure_try_again/ })
        .getAttribute("href"),
    ).toBe("/reserve/$showId");
  });

  it("mentions the payment id in the contact email when present", () => {
    search.paymentId = "pay-123";
    render(<PaymentFailure />);

    expect(
      screen
        .getByRole("link", { name: "reservation@zirkusmond.de" })
        .getAttribute("href"),
    ).toContain("pay-123");
  });
});
