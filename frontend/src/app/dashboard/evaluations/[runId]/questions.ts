import type { Schemas } from "@/lib/api/client";

export type Case = Schemas["EvaluationCase"];
export type Category = Case["category"];
export type Content = NonNullable<Case["content"]>;
export type Answers = NonNullable<Schemas["Assess"]["answers"]>;
/** What has been chosen so far. Every value is text, as in the form. */
export type Chosen = Record<string, string>;
export type Question = { key: string; text: string; options: readonly (readonly [value: string, label: string])[] };

export const CATEGORIES: { key: Category; name: string; task: string }[] = [
  {
    key: "extraction",
    name: "Reading businesses",
    task: "Open the sources and compare. Is what the AI read from them right?",
  },
  {
    key: "deduplication",
    name: "Duplicates",
    task: "Open the sources of both records. The AI's decision is shown after you have answered.",
  },
  {
    key: "verification",
    name: "Evidence",
    task: "Open the sources. Did the AI judge the evidence for this business correctly?",
  },
  {
    key: "trust_scoring",
    name: "Trust scores",
    task: "Score this business yourself from its evidence. Do not open its page in this app first: it shows the AI's score. You see that score after you have answered.",
  },
  {
    key: "campaign_quality",
    name: "Campaign texts",
    task: "Read the campaign as one of the invited businesses would. Judge a Telugu text only if you read Telugu well.",
  },
];

const HAS_VALUE = [
  ["correct", "Correct"],
  ["wrong", "Wrong"],
] as const;
const IS_EMPTY = [
  ["not_stated", "Right, no source says it"],
  ["missing", "Wrong, a source does say it"],
] as const;
const YES_NO = [
  ["yes", "Yes"],
  ["no", "No"],
  ["not_applicable", "Does not apply"],
] as const;
const RATING = [
  ["1", "1 poor"],
  ["2", "2"],
  ["3", "3"],
  ["4", "4"],
  ["5", "5 very good"],
] as const;

/** The questions of one case. Trust scores have a form of their own. */
export function questionsFor(content: Content): Question[] {
  switch (content.category) {
    case "extraction": {
      const field = (key: string, text: string, filled: boolean) => ({
        key,
        text,
        options: filled ? HAS_VALUE : IS_EMPTY,
      });
      return [
        field("name", "Name of the business", true),
        field("places", "Places", content.places.length > 0),
        field("services", "Services", content.services.length > 0),
        field("website", "Website", content.website_url !== null),
        field("source", "The quotes are really in the linked sources", true),
      ];
    }
    case "deduplication":
      return [
        {
          key: "same_business",
          text: "Are these two records the same business?",
          options: [
            ["yes", "Yes, the same"],
            ["no", "No, two businesses"],
          ],
        },
      ];
    case "verification":
      return [
        { key: "quotes_support_claims", text: "Do the quotes support what they are used for?", options: YES_NO },
        {
          key: "sources_independent",
          text: "Are sources that count as separate really independent of each other?",
          options: YES_NO,
        },
        {
          key: "mismatches_right",
          text: "Is what the AI says does not add up right, with nothing overlooked?",
          options: YES_NO,
        },
        {
          key: "uncertainty_right",
          text: "Does the AI say honestly what it could not find or is unsure about?",
          options: YES_NO,
        },
      ];
    case "campaign_quality":
      return [
        { key: "fits_segment", text: "Fits this group of businesses", options: RATING },
        { key: "offers_suitable", text: "The offers are suitable", options: RATING },
        { key: "language_correct", text: "The language is correct", options: RATING },
        { key: "clear", text: "Easy to understand", options: RATING },
        { key: "facts_correct", text: "The facts are right", options: RATING },
        { key: "claims_honest", text: "The promises are honest", options: RATING },
      ];
    case "trust_scoring":
      return [];
  }
}

/** The answers in the form in which the server takes them, or null while something is missing. */
export function toAnswers(content: Content, chosen: Chosen, guide: Schemas["TrustGuide"]): Answers | null {
  if (content.category === "trust_scoring") {
    const score = totalPoints(chosen, guide);
    if (score === null || !chosen.status) return null;
    return { category: content.category, score, status: chosen.status } as Answers;
  }
  const questions = questionsFor(content);
  if (questions.some((q) => !chosen[q.key])) return null;
  const values = questions.map(({ key }) => {
    const value = chosen[key];
    if (content.category === "deduplication") return [key, value === "yes"];
    return [key, content.category === "campaign_quality" ? Number(value) : value];
  });
  return { category: content.category, ...Object.fromEntries(values) } as Answers;
}

export function totalPoints(chosen: Chosen, guide: Schemas["TrustGuide"]): number | null {
  const points = guide.lines.map((line) => chosen[line.dimension]);
  return points.every(Boolean) ? points.reduce((sum, p) => sum + Number(p), 0) : null;
}

/** Shows an earlier answer in the form again. */
export function fromAnswers(answers: Answers | null | undefined): Chosen {
  if (!answers) return {};
  return Object.fromEntries(
    Object.entries(answers)
      .filter(([key]) => key !== "category")
      .map(([key, value]) => [key, typeof value === "boolean" ? (value ? "yes" : "no") : String(value)]),
  );
}
