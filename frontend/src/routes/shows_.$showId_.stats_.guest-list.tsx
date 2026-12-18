import * as Sentry from "@sentry/tanstackstart-react";
import { createFileRoute, notFound } from "@tanstack/react-router";
import { useSuspenseQuery } from "@tanstack/react-query";

import ContentSection from "#/components/zirkusmond/general/ContentSection";
import PageContainer from "#/components/zirkusmond/general/PageContainer";
import PageHeader from "#/components/zirkusmond/general/PageHeader";
import SectionCard from "#/components/zirkusmond/general/SectionCard";
import GuestListForm from "#/components/zirkusmond/show/GuestListForm";
import type { GuestListSubmission } from "#/components/zirkusmond/show/GuestListForm";
import { ApiError, showStatsQueryOptions } from "#/lib/api.ts";

interface GuestListSearch {
  token: string;
}

const validateGuestListSearch = (
  search: Record<string, unknown>,
): GuestListSearch => {
  return {
    token: typeof search.token === "string" ? search.token : "",
  };
};

// TODO: wire up to the backend endpoint once it exists.
const submitGuestList = async (data: GuestListSubmission) => {
  console.log("DATA", data);
};

const RouteComponent = () => {
  const { showId } = Route.useParams();
  const { token } = Route.useSearch();
  const { data: stats } = useSuspenseQuery(
    showStatsQueryOptions(showId, token),
  );

  return (
    <PageContainer>
      <PageHeader>Add guest list / reduced tickets</PageHeader>
      <h5 className="text-white text-center">
        This page is only visible to people with the link
      </h5>
      <ContentSection className="text-white max-w-3xl mx-auto">
        <SectionCard>
          <GuestListForm
            showId={showId}
            token={token}
            events={stats.events}
            onSubmit={submitGuestList}
          />
        </SectionCard>
      </ContentSection>
    </PageContainer>
  );
};

export const Route = createFileRoute("/shows_/$showId_/stats_/guest-list")({
  onError: ({ error }) => {
    if (typeof window === "undefined") Sentry.captureException(error);
  },
  validateSearch: validateGuestListSearch,
  loaderDeps: ({ search }) => ({ token: search.token }),
  loader: async ({ context: { queryClient }, params, deps, preload }) => {
    try {
      return await queryClient.query({
        ...showStatsQueryOptions(params.showId, deps.token, { preload }),
        staleTime: "static",
      });
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) throw notFound();
      throw error;
    }
  },
  head: ({ loaderData }) => ({
    meta: loaderData
      ? [{ title: `Zirkus Mond – Gästeliste ${loaderData.showTitle}` }]
      : [],
  }),
  component: RouteComponent,
});
