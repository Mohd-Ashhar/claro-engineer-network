import { ExternalLink } from "lucide-react";
import { AUTHENTICITY, FRESHNESS, GROUNDING } from "@/components/evidence-card";
import { MessageText } from "@/components/message-text";
import { Badge } from "@/components/ui/badge";
import type { Schemas } from "@/lib/api/client";
import { formatDate, formatRupees, humanize } from "@/lib/format";
import { label } from "@/lib/labels";
import type { Content } from "./questions";

/** What the AI produced, with the sources a person needs to check it. */
export function CaseContent({ content }: { content: Content }) {
  switch (content.category) {
    case "extraction":
      return (
        <>
          <Facts
            rows={[
              ["Name", content.name],
              ["Places", content.places.join("; ")],
              ["Services", content.services.map((s) => humanize(s)).join(", ")],
              ["Website", content.website_url],
            ]}
          />
          <Quotes quotes={content.quotes} />
        </>
      );
    case "deduplication":
      return (
        <div className="grid gap-4 xl:grid-cols-2">
          {[content.left, content.right].map((record, i) => (
            <div key={i} className="min-w-0 space-y-3">
              <h3 className="text-sm font-medium">Record {i + 1}</h3>
              <Facts
                rows={[
                  ["Name", record.name],
                  ["Town", record.town],
                  ["District", record.district],
                  ["Website", record.website_url],
                ]}
              />
              <Quotes quotes={record.quotes} />
            </div>
          ))}
        </div>
      );
    case "verification":
      return (
        <>
          <Facts rows={[["Business", content.name]]} />
          {content.summary && <Section title="The AI's summary">{content.summary}</Section>}
          <Section title="Does not add up, according to the AI">
            <Items items={content.mismatches} none="Nothing" />
          </Section>
          <Section title="Could not be found, according to the AI">
            <Items items={content.missing_evidence} none="Nothing" />
          </Section>
          <Quotes quotes={content.quotes} />
        </>
      );
    case "trust_scoring":
      return (
        <>
          <Facts rows={[["Business", content.name]]} />
          {content.mismatches.length > 0 && (
            <Section title="Does not add up">
              <Items items={content.mismatches} />
            </Section>
          )}
          <Quotes quotes={content.quotes} />
        </>
      );
    case "campaign_quality":
      return (
        <>
          <Facts
            rows={[
              ["Campaign", content.campaign_name],
              ["Language", label(content.language)],
              ["Group", `${content.segment_name} (${content.audience_size})`],
              ["Who they are", content.segment_description],
            ]}
          />
          <Section title="Offers">
            <ul className="space-y-2">
              {content.offers.map((o) => (
                <li key={o.name}>
                  <span className="font-medium text-foreground">{o.name}</span>: {o.description}{" "}
                  {formatRupees(o.reward_per_engineer)} each, for {o.target_participants}{" "}
                  {o.target_participants === 1 ? "person" : "people"}. {o.conditions.join(". ")}
                </li>
              ))}
            </ul>
          </Section>
          {content.texts.map((text) => (
            <Section key={text.message_type} title={humanize(text.message_type)}>
              <div lang={content.language} className="space-y-3 whitespace-pre-line text-foreground">
                {text.subject && <p className="font-medium">{text.subject}</p>}
                <MessageText>{text.message_body}</MessageText>
                {text.follow_up_body && (
                  <>
                    <p lang="en" className="text-xs text-muted-foreground">
                      Follow-up
                    </p>
                    <MessageText>{text.follow_up_body}</MessageText>
                  </>
                )}
              </div>
            </Section>
          ))}
        </>
      );
  }
}

function Facts({ rows }: { rows: [string, string | null | undefined][] }) {
  return (
    <dl className="divide-y rounded-md border text-sm">
      {rows.map(([name, value]) => (
        <div key={name} className="grid gap-x-4 px-3 py-2 sm:grid-cols-[8rem_minmax(0,1fr)]">
          <dt className="text-muted-foreground">{name}</dt>
          <dd className="font-medium break-words">{value || <span className="text-muted-foreground">Left empty</span>}</dd>
        </div>
      ))}
    </dl>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="space-y-1 text-sm">
      <h3 className="font-medium">{title}</h3>
      <div className="max-w-prose text-muted-foreground">{children}</div>
    </section>
  );
}

function Items({ items, none }: { items: string[]; none?: string }) {
  if (items.length === 0) return <p>{none}</p>;
  return (
    <ul className="list-disc space-y-0.5 pl-5">
      {items.map((text) => (
        <li key={text}>{text}</li>
      ))}
    </ul>
  );
}

type Quote = Schemas["Quote"] | Schemas["JudgedQuote"];

function Quotes({ quotes }: { quotes: Quote[] }) {
  return (
    <section className="space-y-2">
      <h3 className="text-sm font-medium">
        {quotes.length} {quotes.length === 1 ? "quote" : "quotes"} from the sources
      </h3>
      <ul className="divide-y rounded-md border">
        {quotes.map((q, i) => (
          <li key={i} className="space-y-1.5 px-3 py-2.5 text-sm">
            <p className="flex flex-wrap items-center gap-2">
              <span className="font-medium">{label(q.claim)}</span>
              {"supports" in q && !q.supports && <Badge variant="outline">Counts against it</Badge>}
            </p>
            <blockquote className="border-l-2 pl-3 break-words whitespace-pre-line text-muted-foreground">
              {q.excerpt}
            </blockquote>
            <p className="text-xs">
              <a
                href={q.source_url}
                target="_blank"
                rel="noopener noreferrer nofollow"
                className="inline-flex items-center gap-1 font-medium text-primary hover:underline"
              >
                {q.source_name}
                <ExternalLink className="size-3" aria-hidden />
                <span className="sr-only">(opens in a new tab)</span>
              </a>
              {q.access_mode !== "fetched" && (
                <span className="text-muted-foreground"> · search summary, the page was not read</span>
              )}
            </p>
            {"authenticity" in q && (
              <p className="text-xs text-muted-foreground">
                {AUTHENTICITY[q.authenticity]?.text} · {GROUNDING[q.grounding]?.text} · {FRESHNESS[q.freshness]?.text}
                {q.evidence_date && ` (${formatDate(q.evidence_date)})`}
              </p>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
