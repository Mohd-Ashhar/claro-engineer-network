"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button, buttonVariants } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { api, type Schemas } from "@/lib/api/client";
import { cn } from "@/lib/utils";
import { RegistrationForm } from "./registration-form";
import { LANGUAGES, type Language, problemText, TEXTS, type Texts } from "./texts";

type Page = Schemas["JoinPage"];

/** Works without an account. The address holds the invitation, and nothing else is needed. */
export function JoinView({ token }: { token: string }) {
  const [language, setLanguage] = useState<Language>("en");
  const [registered, setRegistered] = useState<Schemas["Registered"] | null>(null);
  const t = TEXTS[language];
  const query = useQuery({
    queryKey: ["join", token],
    queryFn: () => api<Page>(`/join/${encodeURIComponent(token)}`, { anonymous: true }),
    // A page that reloads itself while someone reads the notice would be confusing.
    refetchOnWindowFocus: false,
    staleTime: Infinity,
  });
  return (
    <main lang={language} className="mx-auto w-full max-w-xl flex-1 space-y-8 px-4 py-6 sm:py-10">
      <div className="flex items-center justify-between gap-4">
        <p className="font-semibold text-primary" lang="en">
          Claro Energy
        </p>
        <div role="group" aria-label="Language" className="flex rounded-lg border bg-card p-0.5">
          {(Object.keys(LANGUAGES) as Language[]).map((key) => (
            <button
              key={key}
              type="button"
              lang={key}
              aria-pressed={language === key}
              onClick={() => setLanguage(key)}
              className={cn(
                "min-h-9 rounded-md px-3 text-sm outline-none focus-visible:ring-3 focus-visible:ring-ring/50",
                language === key && "bg-primary font-medium text-primary-foreground",
              )}
            >
              {LANGUAGES[key]}
            </button>
          ))}
        </div>
      </div>
      {registered ? (
        <Welcome registered={registered} t={t} />
      ) : query.data ? (
        <>
          <Invitation page={query.data} language={language} t={t} />
          <RegistrationForm token={token} page={query.data} language={language} t={t} onRegistered={setRegistered} />
        </>
      ) : query.isError ? (
        <Alert variant="destructive">
          <AlertDescription className="space-y-3">
            <p>{problemText(query.error, t)}</p>
            <Button variant="outline" onClick={() => query.refetch()}>
              {t.again}
            </Button>
          </AlertDescription>
        </Alert>
      ) : (
        <div role="status" aria-label={t.loading} className="space-y-3">
          <Skeleton className="h-8 w-3/4" />
          <Skeleton className="h-24 w-full" />
          <Skeleton className="h-64 w-full" />
        </div>
      )}
    </main>
  );
}

function Invitation({ page, language, t }: { page: Page; language: Language; t: Texts }) {
  // A campaign may be written in one language only.
  const written = page.invitation[language] ? language : language === "en" ? "te" : "en";
  const invitation = page.invitation[written];
  return (
    <>
      <header className="space-y-3">
        <h1 className="text-2xl font-semibold tracking-tight text-balance">{t.title}</h1>
        <p className="text-muted-foreground">{page.about[language]}</p>
      </header>
      {invitation && (
        <section className="space-y-2 border-l-2 border-primary pl-4">
          <h2 className="text-sm font-medium text-muted-foreground">{t.invitation}</h2>
          <p lang={written} className="whitespace-pre-line">
            {invitation}
          </p>
        </section>
      )}
      {page.offers.length > 0 && (
        <section className="space-y-3">
          <div>
            <h2 className="text-lg font-semibold">{t.offers}</h2>
            <p className="text-sm text-muted-foreground">
              {t.offersNote} {t.descriptionNote}
            </p>
          </div>
          <ul className="divide-y rounded-lg border bg-card">
            {page.offers.map((offer) => (
              <li key={offer.offer_type} className="space-y-2 p-4">
                <div>
                  <h3 className="font-medium">{offer.name[language]}</h3>
                  <p lang="en">{offer.description}</p>
                </div>
                <ul className="list-disc space-y-0.5 pl-5 text-sm text-muted-foreground">
                  {offer.conditions.map((condition) => (
                    <li key={condition.en}>{condition[language]}</li>
                  ))}
                  <li className={cn(!offer.still_open && "font-medium text-foreground")}>
                    {offer.still_open ? t.atMost(offer.limited_to) : t.taken}
                  </li>
                </ul>
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  );
}

function Welcome({ registered, t }: { registered: Schemas["Registered"]; t: Texts }) {
  const total = registered.points.reduce((sum, p) => sum + p.points, 0);
  return (
    <section role="status" className="space-y-6">
      <div className="space-y-1">
        <h1 className="text-2xl font-semibold tracking-tight text-balance">{t.done(registered.display_name)}</h1>
        <p className="text-muted-foreground">{t.offersNote}</p>
      </div>
      <div className="rounded-lg border bg-card">
        <p className="border-b px-4 py-3 text-lg font-semibold tabular-nums">{t.points(total)}</p>
        <dl className="divide-y">
          {registered.points.map((p) => (
            <div key={p.reason} className="flex justify-between gap-4 px-4 py-2.5">
              <dt className="text-muted-foreground">{t.reasons[p.reason]}</dt>
              <dd className="font-medium tabular-nums">{p.points}</dd>
            </div>
          ))}
        </dl>
      </div>
      <Link href="/network/leaderboard" className={cn(buttonVariants(), "h-11 px-5")}>
        {t.leaderboard}
      </Link>
    </section>
  );
}
