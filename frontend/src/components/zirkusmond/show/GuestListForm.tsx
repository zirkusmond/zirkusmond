import { useState } from "react";
import type { FormEvent } from "react";
import { Link } from "@tanstack/react-router";
import { ArrowLeft, Loader2, UserPlus } from "lucide-react";

import { Button } from "#/components/ui/button.tsx";
import DynamicForm from "#/components/zirkusmond/form/DynamicForm";
import NavigationButtonWrapper from "#/components/zirkusmond/general/NavigationButtonWrapper";
import { FieldType } from "#/components/zirkusmond/reserve/formFieldBuilders";
import type { DynamicFieldConfig } from "#/components/zirkusmond/reserve/formFieldBuilders";
import { isValidEmail } from "#/components/zirkusmond/reserve/validateForm";
import type { ShowStatsEvent } from "#/components/zirkusmond/show/ShowStatsTable";

export type GuestListTicketType = "guest_list" | "reduced";

export interface GuestListGuest {
  name: string;
  email: string;
  ticketType: GuestListTicketType;
}

export interface GuestListSubmission {
  eventId: string;
  guests: GuestListGuest[];
}

export const REDUCED_TICKET_PRICE = 10;
const MIN_GUESTS = 1;
const MAX_GUESTS = 5;

const TICKET_TYPE_OPTIONS: { value: GuestListTicketType; label: string }[] = [
  { value: "guest_list", label: "Guest list (free)" },
  { value: "reduced", label: `Reduced (${REDUCED_TICKET_PRICE} €)` },
];

const REQUIRED_ERROR = "Please fill out this field";

const emptyGuest = (): GuestListGuest => ({
  name: "",
  email: "",
  ticketType: "guest_list",
});

export const validateGuestListForm = (
  data: GuestListSubmission,
): Record<string, string> => {
  const errors: Record<string, string> = {};
  if (!data.eventId) errors["event"] = "Please select a date";
  data.guests.forEach((guest, i) => {
    if (!guest.name) errors[`guest-${i}-name`] = REQUIRED_ERROR;
    if (!guest.email) {
      errors[`guest-${i}-email`] = REQUIRED_ERROR;
    } else if (!isValidEmail(guest.email)) {
      errors[`guest-${i}-email`] = "Please enter a valid email address";
    }
  });
  return errors;
};

interface GuestListFormProps {
  showId: string;
  token: string;
  events: Pick<ShowStatsEvent, "id" | "timeAndDate">[];
  onSubmit: (data: GuestListSubmission) => Promise<void> | void;
}

const GuestListForm = ({
  showId,
  token,
  events,
  onSubmit,
}: GuestListFormProps) => {
  // With a single event there's nothing to choose, so preselect it and hide
  // the selector.
  const [eventId, setEventId] = useState(() =>
    events.length === 1 ? String(events[0].id) : "",
  );
  const [guests, setGuests] = useState<GuestListGuest[]>(() => [emptyGuest()]);
  const [invitor, setInvitor] = useState(() => "");
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const [isProcessing, setIsProcessing] = useState(false);

  const clearFieldError = (id: string) =>
    setFieldErrors((prev) => {
      if (!(id in prev)) return prev;
      const next = { ...prev };
      delete next[id];
      return next;
    });

  // Grow/shrink the guest list while keeping details already entered.
  const setGuestCount = (count: number) => {
    const clamped = Math.min(MAX_GUESTS, Math.max(MIN_GUESTS, count));
    setGuests((prev) =>
      Array.from({ length: clamped }, (_, i) => prev[i] ?? emptyGuest()),
    );
  };

  const updateGuest = (index: number, patch: Partial<GuestListGuest>) =>
    setGuests((prev) =>
      prev.map((guest, i) => (i === index ? { ...guest, ...patch } : guest)),
    );

  const handleSubmit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError(null);
    const data: GuestListSubmission = {
      eventId,
      guests: guests.map((guest) => ({
        ...guest,
        name: guest.name.trim(),
        email: guest.email.trim(),
      })),
    };
    const errors = validateGuestListForm(data);
    setFieldErrors(errors);
    if (Object.keys(errors).length > 0) {
      document.getElementById(Object.keys(errors)[0])?.focus();
      return;
    }
    setIsProcessing(true);
    try {
      await onSubmit(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong.");
    } finally {
      setIsProcessing(false);
    }
  };

  const eventField: DynamicFieldConfig[] =
    events.length > 1
      ? [
          {
            fieldType: FieldType.Select,
            id: "event",
            label: "Event",
            placeholder: "Select date",
            value: eventId,
            onChange: (id) => {
              setEventId(id);
              clearFieldError("event");
            },
            error: fieldErrors["event"],
            options: events.map((event) => ({
              value: String(event.id),
              label: event.timeAndDate,
            })),
          },
        ]
      : [];

  const ticketFields: DynamicFieldConfig[] = [
    ...eventField,
    {
      fieldType: FieldType.Number,
      id: "guest-count",
      label: "Number of guests",
      value: guests.length,
      onChange: setGuestCount,
      min: MIN_GUESTS,
      max: MAX_GUESTS,
    },
    {
      fieldType: FieldType.Text,
      id: "inviter-name",
      label: "Your name",
      value: invitor,
      onChange: (e) => setInvitor(e.target.value),
    },
  ];

  const buildGuestFields = (
    guest: GuestListGuest,
    i: number,
  ): DynamicFieldConfig[] => [
    {
      fieldType: FieldType.Text,
      id: `guest-${i}-name`,
      label: "Name",
      required: true,
      value: guest.name,
      error: fieldErrors[`guest-${i}-name`],
      onChange: (e) => {
        updateGuest(i, { name: e.target.value });
        clearFieldError(`guest-${i}-name`);
      },
    },
    {
      fieldType: FieldType.Text,
      id: `guest-${i}-email`,
      label: "Email",
      type: "email",
      required: true,
      value: guest.email,
      error: fieldErrors[`guest-${i}-email`],
      onChange: (e) => {
        updateGuest(i, { email: e.target.value });
        clearFieldError(`guest-${i}-email`);
      },
    },
    {
      fieldType: FieldType.Select,
      id: `guest-${i}-ticket-type`,
      label: "Ticket type",
      placeholder: "Select ticket type",
      value: guest.ticketType,
      onChange: (value) =>
        updateGuest(i, { ticketType: value as GuestListTicketType }),
      options: TICKET_TYPE_OPTIONS,
    },
  ];

  const total =
    guests.filter((guest) => guest.ticketType === "reduced").length *
    REDUCED_TICKET_PRICE;

  return (
    <form onSubmit={handleSubmit} noValidate>
      <DynamicForm fields={ticketFields} />

      <div className="my-8 flex flex-col gap-6">
        {guests.map((guest, i) => (
          <DynamicForm
            key={i}
            title={`Guest ${i + 1}`}
            fields={buildGuestFields(guest, i)}
          />
        ))}
      </div>

      <div className="my-3 sm:my-4 text-center">
        <h4>
          Total: <span className="font-bold">{total.toFixed(2)}</span> €
        </h4>
      </div>

      {error && (
        <div className="mb-4 p-3 bg-white/10 border-2 border-destructive text-xl">
          <p className="text-red-300 text-center">{error}</p>
        </div>
      )}

      <NavigationButtonWrapper>
        <Button
          type="submit"
          disabled={isProcessing}
          className="sm:min-w-[200px]"
        >
          {isProcessing ? <Loader2 className="animate-spin" /> : <UserPlus />}
          {isProcessing ? "Processing..." : "Add guests"}
        </Button>
        <Button asChild variant="secondary">
          <Link
            to="/shows/$showId/stats"
            params={{ showId }}
            search={{ token }}
          >
            <ArrowLeft />
            Back to stats
          </Link>
        </Button>
      </NavigationButtonWrapper>
    </form>
  );
};

export default GuestListForm;
