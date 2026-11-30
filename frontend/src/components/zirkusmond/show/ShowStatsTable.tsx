import type { ReactNode } from "react";

export interface ShowStatsCounts {
  reservationCapacity: number;
  soldTickets: number;
  guestListTickets: number;
  guestListAllowance: number;
  reducedTickets: number;
  reducedTicketAllowance: number;
  totalTickets: number;
  revenue: number;
}

export interface ShowStatsEvent extends ShowStatsCounts {
  id: number;
  timeAndDate: string;
}

export interface ShowStats {
  showTitle: string;
  events: ShowStatsEvent[];
  totals: ShowStatsCounts;
}

const formatRevenue = (value: number) =>
  new Intl.NumberFormat("de-DE", {
    style: "currency",
    currency: "EUR",
  }).format(value);

// Every numeric column, in display order. Header, event rows and the total row
// all render from this list so they can't drift apart.
const COLUMNS: { label: string; render: (c: ShowStatsCounts) => ReactNode }[] =
  [
    { label: "Tickets sold", render: (c) => c.soldTickets },
    {
      label: "Guest list",
      render: (c) => `${c.guestListTickets} / ${c.guestListAllowance}`,
    },
    {
      label: "Reduced",
      render: (c) => `${c.reducedTickets} / ${c.reducedTicketAllowance}`,
    },
    {
      label: "Total tickets",
      render: (c) => `${c.totalTickets} / ${c.reservationCapacity}`,
    },
    { label: "Revenue", render: (c) => formatRevenue(Number(c.revenue)) },
  ];

// The last column sits flush right; the others get padding on both sides.
const columnPadding = (index: number) =>
  index === COLUMNS.length - 1 ? "md:pl-4" : "md:px-4";

const ShowStatsTable = ({ stats }: { stats: ShowStats }) => (
  <table className="block w-full text-left md:table">
    <thead className="hidden md:table-header-group">
      <tr className="border-b border-white/40 text-lg uppercase tracking-wide text-primary">
        <th className="pb-3 pr-4 font-semibold">Event</th>
        {COLUMNS.map((column, i) => (
          <th
            key={column.label}
            className={`pb-3 text-right font-semibold ${i === COLUMNS.length - 1 ? "pl-4" : "px-4"}`}
          >
            {column.label}
          </th>
        ))}
      </tr>
    </thead>
    <tbody className="block md:table-row-group">
      {stats.events.map((event) => (
        <tr
          key={event.id}
          className="mb-3 block border border-white/50 p-4 last:mb-0 md:mb-0 md:table-row md:border-0 md:border-b md:p-0"
        >
          <td className="flex items-center justify-between gap-4 py-1 md:table-cell md:py-3 md:pr-4">
            <span className="font-semibold text-white/70 md:hidden">Event</span>
            <span className="text-base">{event.timeAndDate}</span>
          </td>
          {COLUMNS.map((column, i) => (
            <td
              key={column.label}
              className={`flex items-center justify-between gap-4 py-1 md:table-cell md:py-3 md:text-right ${columnPadding(i)}`}
            >
              <span className="font-semibold text-white/70 md:hidden">
                {column.label}
              </span>
              <span className="text-base">{column.render(event)}</span>
            </td>
          ))}
        </tr>
      ))}
      {stats.events.length === 0 && (
        <tr className="block md:table-row">
          <td
            colSpan={COLUMNS.length + 1}
            className="block py-6 text-center text-base text-white/70 md:table-cell"
          >
            No events yet.
          </td>
        </tr>
      )}
    </tbody>
    {stats.events.length > 1 && (
      <tfoot className="block md:table-footer-group">
        <tr className="mt-4 block border border-white/20 p-4 font-semibold text-lg md:mt-0 md:table-row md:border-0 md:border-t md:border-white/40">
          <td className="block pb-2 md:table-cell md:pb-0 md:pr-4 md:pt-3">
            Total
          </td>
          {COLUMNS.map((column, i) => (
            <td
              key={column.label}
              className={`flex items-center justify-between gap-4 py-1 md:table-cell md:pt-3 md:text-right ${columnPadding(i)}`}
            >
              <span className="text-base font-semibold text-white/70 md:hidden">
                {column.label}
              </span>
              <span className="text-base md:text-lg">
                {column.render(stats.totals)}
              </span>
            </td>
          ))}
        </tr>
      </tfoot>
    )}
  </table>
);

export default ShowStatsTable;
