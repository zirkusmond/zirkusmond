import * as Sentry from "@sentry/tanstackstart-react";
import { Link, createFileRoute, notFound } from "@tanstack/react-router";
import { useSuspenseQuery } from "@tanstack/react-query";
import { UserPlus } from "lucide-react";

import { Button } from "#/components/ui/button.tsx";
import ContentSection from "#/components/zirkusmond/general/ContentSection";
import PageContainer from "#/components/zirkusmond/general/PageContainer";
import PageHeader from "#/components/zirkusmond/general/PageHeader";
import SectionCard from "#/components/zirkusmond/general/SectionCard";
import ShowStatsTable from "#/components/zirkusmond/show/ShowStatsTable";
import { ApiError, showStatsQueryOptions } from "#/lib/api.ts";

interface ShowStatsSearch {
  token: string;
}

const validateShowStatsSearch = (
  search: Record<string, unknown>,
): ShowStatsSearch => {
  return {
    token: typeof search.token === "string" ? search.token : "",
  };
};

const RouteComponent = () => {
  const { showId } = Route.useParams();
  const { token } = Route.useSearch();
  const { data: stats } = useSuspenseQuery(
    showStatsQueryOptions(showId, token),
  );

  return (
    <PageContainer>
      <PageHeader>Show ticket sales for {stats.showTitle}</PageHeader>
      <h5 className="text-white text-center">
        This page is only visible to people with the link
      </h5>
      <ContentSection className="text-white max-w-5xl mx-auto">
        <SectionCard>
          <ShowStatsTable stats={stats} />
          <div className="mt-8 flex justify-center">
            <Button asChild size={"sm"}>
              <Link
                to="/shows/$showId/stats/guest-list"
                params={{ showId }}
                search={{ token }}
              >
                <UserPlus />
                Add guest list / reduced ticket
              </Link>
            </Button>
          </div>
        </SectionCard>
      </ContentSection>
    </PageContainer>
  );
};

export const Route = createFileRoute("/shows_/$showId_/stats")({
  onError: ({ error }) => {
    if (typeof window === "undefined") Sentry.captureException(error);
  },
  validateSearch: validateShowStatsSearch,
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
      ? [
          { title: `Zirkus Mond – ${loaderData.showTitle}` },
          {
            name: "description",
            content: `Ticketverkauf für ${loaderData.showTitle}`,
          },
        ]
      : [],
  }),
  component: RouteComponent,
});
