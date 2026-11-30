import { afterEach, describe, expect, it } from "vitest";
import { cleanup, render, screen, within } from "@testing-library/react";

import ShowStatsTable from "./ShowStatsTable";
import type {
  ShowStats,
  ShowStatsCounts,
  ShowStatsEvent,
} from "./ShowStatsTable";

afterEach(cleanup);

const COLUMN_LABELS = [
  "Event",
  "Tickets sold",
  "Guest list",
  "Reduced",
  "Total tickets",
  "Revenue",
];

const counts = (overrides: Partial<ShowStatsCounts> = {}): ShowStatsCounts => ({
  reservationCapacity: 150,
  soldTickets: 40,
  guestListTickets: 3,
  guestListAllowance: 10,
  reducedTickets: 5,
  reducedTicketAllowance: 20,
  totalTickets: 48,
  revenue: 812.5,
  ...overrides,
});

const event = (
  id: number,
  timeAndDate: string,
  overrides: Partial<ShowStatsCounts> = {},
): ShowStatsEvent => ({ id, timeAndDate, ...counts(overrides) });

const renderTable = (stats: Partial<ShowStats>) =>
  render(
    <ShowStatsTable
      stats={{ showTitle: "Show", events: [], totals: counts(), ...stats }}
    />,
  );

// Visible text of each cell, minus the mobile-only label span.
const cellValues = (row: HTMLElement) =>
  within(row)
    .getAllByRole("cell")
    .map((cell) => cell.lastElementChild?.textContent ?? cell.textContent);

// Intl's de-DE currency output uses a non-breaking space (U+00A0) before the euro sign.
const NBSP = String.fromCharCode(0xa0);
const normalize = (values: (string | null)[]) =>
  values.map((v) => v?.replaceAll(NBSP, " "));

describe("ShowStatsTable", () => {
  it("renders the column headers in order", () => {
    renderTable({ events: [event(1, "13.11.26")] });
    expect(
      screen.getAllByRole("columnheader").map((th) => th.textContent),
    ).toEqual(COLUMN_LABELS);
  });

  it("renders each event's counts against their allowances and capacity", () => {
    renderTable({ events: [event(1, "13.11.26")] });
    const [, row] = screen.getAllByRole("row");
    expect(normalize(cellValues(row))).toEqual([
      "13.11.26",
      "40",
      "3 / 10",
      "5 / 20",
      "48 / 150",
      "812,50 €",
    ]);
  });

  it("shows the totals row only when there is more than one event", () => {
    const { unmount } = renderTable({ events: [event(1, "13.11.26")] });
    expect(screen.queryByText("Total")).toBeNull();
    unmount();

    renderTable({
      events: [event(1, "13.11.26"), event(2, "14.11.26")],
      totals: counts({
        reservationCapacity: 300,
        soldTickets: 80,
        guestListTickets: 6,
        guestListAllowance: 20,
        reducedTickets: 10,
        reducedTicketAllowance: 40,
        totalTickets: 96,
        revenue: 1625,
      }),
    });
    const totalRow = screen.getByText("Total").closest("tr")!;
    expect(normalize(cellValues(totalRow))).toEqual([
      "Total",
      "80",
      "6 / 20",
      "10 / 40",
      "96 / 300",
      "1.625,00 €",
    ]);
  });

  it("shows an empty state spanning every column", () => {
    renderTable({ events: [] });
    const cell = screen.getByText("No events yet.");
    expect(cell.getAttribute("colspan")).toBe(String(COLUMN_LABELS.length));
  });
});
