import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import StripePaymentForm from "./StripePaymentForm";

const confirmPayment = vi.fn();
const submit = vi.fn();

vi.mock("@stripe/react-stripe-js", () => ({
  PaymentElement: () => <div data-testid="payment-element" />,
  useStripe: () => ({ confirmPayment }),
  useElements: () => ({ submit }),
}));

// The real module pulls in TanStack Start server-only code.
vi.mock("#/lib/api.ts", () => ({
  reservationDetailQueryOptions: (reservationId: string) => ({
    queryKey: ["reservation", reservationId],
    queryFn: () => ({
      firstName: "Akim",
      lastName: "Kushnerovich",
      email: "akim@example.com",
    }),
  }),
}));

const onSuccess = vi.fn();
const onError = vi.fn();
const onCancel = vi.fn();

const renderForm = () =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <StripePaymentForm
        reservationId="res-1"
        onSuccess={onSuccess}
        onError={onError}
        onCancel={onCancel}
      />
    </QueryClientProvider>,
  );

const pay = () =>
  fireEvent.click(screen.getByRole("button", { name: /button_pay_now/ }));

const stripeError = (type: string, message: string) => ({
  error: { type, message },
});

beforeEach(() => {
  vi.clearAllMocks();
  submit.mockResolvedValue({});
});

afterEach(cleanup);

describe("StripePaymentForm", () => {
  it("stays on the form and shows Stripe's message when the card is declined", async () => {
    confirmPayment.mockResolvedValue(
      stripeError("card_error", "Your card was declined."),
    );
    renderForm();

    pay();

    expect(await screen.findByText("Your card was declined.")).toBeTruthy();
    expect(onError).not.toHaveBeenCalled();
    expect(onSuccess).not.toHaveBeenCalled();
    expect(screen.getByTestId("payment-element")).toBeTruthy();
    // Pay button is usable again so the customer can retry.
    const payButton = screen.getByRole<HTMLButtonElement>("button", {
      name: /button_pay_now/,
    });
    expect(payButton.disabled).toBe(false);
  });

  it("stays on the form when 3-D Secure authentication fails", async () => {
    // Stripe reports failed authentication as a card_error too.
    confirmPayment.mockResolvedValue(
      stripeError(
        "card_error",
        "We are unable to authenticate your payment method.",
      ),
    );
    renderForm();

    pay();

    expect(
      await screen.findByText(
        "We are unable to authenticate your payment method.",
      ),
    ).toBeTruthy();
    expect(onError).not.toHaveBeenCalled();
  });

  it("stays on the form and shows the message for validation errors", async () => {
    confirmPayment.mockResolvedValue(
      stripeError("validation_error", "Your card number is incomplete."),
    );
    renderForm();

    pay();

    expect(
      await screen.findByText("Your card number is incomplete."),
    ).toBeTruthy();
    expect(onError).not.toHaveBeenCalled();
  });

  it("lets the customer retry with another card after a decline", async () => {
    confirmPayment
      .mockResolvedValueOnce(
        stripeError("card_error", "Your card was declined."),
      )
      .mockResolvedValueOnce({});
    renderForm();

    pay();
    await screen.findByText("Your card was declined.");

    pay();

    await waitFor(() => expect(onSuccess).toHaveBeenCalledOnce());
    expect(screen.queryByText("Your card was declined.")).toBeNull();
    expect(onError).not.toHaveBeenCalled();
    expect(confirmPayment).toHaveBeenCalledTimes(2);
  });

  it("calls onError for unexpected Stripe errors", async () => {
    confirmPayment.mockResolvedValue(
      stripeError("api_error", "Something went wrong."),
    );
    renderForm();

    pay();

    await waitFor(() => expect(onError).toHaveBeenCalledOnce());
    expect(onSuccess).not.toHaveBeenCalled();
  });

  it("calls onError when confirmPayment throws", async () => {
    confirmPayment.mockRejectedValue(new Error("Network down"));
    renderForm();

    pay();

    await waitFor(() => expect(onError).toHaveBeenCalledOnce());
  });

  it("calls onSuccess when the payment goes through", async () => {
    confirmPayment.mockResolvedValue({});
    renderForm();

    pay();

    await waitFor(() => expect(onSuccess).toHaveBeenCalledOnce());
    expect(onError).not.toHaveBeenCalled();
  });

  it("does not confirm the payment when the Elements input is invalid", async () => {
    submit.mockResolvedValue({ error: { type: "validation_error" } });
    renderForm();

    pay();

    await waitFor(() => expect(submit).toHaveBeenCalled());
    expect(confirmPayment).not.toHaveBeenCalled();
    expect(onError).not.toHaveBeenCalled();
  });
});
