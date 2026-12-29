import type { Schemas } from "@/lib/api/client";

type Campaign = Schemas["CampaignDetail"];
export type Language = Schemas["CampaignMessage"]["language"];
export type OfferType = Schemas["CampaignOffer"]["offer_type"];

export const TEXTS = {
  campaign_name: "Campaign name",
  campaign_angle: "Angle",
  value_proposition: "What a partner gets",
  campaign_objective: "Objective",
  target_audience: "Who is addressed",
} as const;
export type TextKey = keyof typeof TEXTS;
export type MessageForm = { subject: string; body: string; followUp: string; invitation: string };
/** Figures stay text while somebody types. */
export type OfferForm = {
  id: number;
  type: OfferType;
  description: string;
  reward: string;
  participants: string;
  conditions: string[];
};
export type CampaignForm = {
  texts: Record<TextKey, string>;
  messages: Record<Language, MessageForm>;
  offers: OfferForm[];
};

export function toForm(campaign: Campaign): CampaignForm {
  const message = (language: Language): MessageForm => {
    const part = (type: string) => campaign.messages.find((m) => m.language === language && m.message_type === type);
    const first = part("initial_outreach");
    return {
      subject: first?.subject ?? "",
      body: first?.message_body ?? "",
      followUp: first?.follow_up_body ?? "",
      invitation: part("invitation")?.message_body ?? "",
    };
  };
  return {
    texts: {
      campaign_name: campaign.campaign_name,
      campaign_angle: campaign.campaign_angle,
      value_proposition: campaign.value_proposition,
      campaign_objective: campaign.campaign_objective,
      target_audience: campaign.target_audience,
    },
    messages: { en: message("en"), te: message("te") },
    offers: campaign.offers.map((o, id) => ({
      id,
      type: o.offer_type,
      description: o.offer_description,
      reward: String(Number(o.reward_per_engineer)),
      participants: String(o.target_participants),
      conditions: o.eligibility_conditions,
    })),
  };
}

export const figures = (offers: OfferForm[]): Schemas["OfferFigures"][] =>
  offers.map((o) => ({
    offer_type: o.type,
    reward_per_engineer: Number(o.reward) || 0,
    target_participants: Math.trunc(Number(o.participants)) || 0,
  }));

/** Only what changed, so that untouched messages stay marked as written by the AI. Null if nothing did. */
export function toUpdate(before: CampaignForm, now: CampaignForm, version: number): Schemas["CampaignUpdate"] | null {
  const update: Schemas["CampaignUpdate"] = { version };
  for (const key of Object.keys(TEXTS) as TextKey[]) {
    if (now.texts[key] !== before.texts[key]) update[key] = now.texts[key].trim();
  }
  const messages: Schemas["MessageInput"][] = [];
  for (const language of ["en", "te"] as const) {
    const [was, is] = [before.messages[language], now.messages[language]];
    if (was.subject !== is.subject || was.body !== is.body || was.followUp !== is.followUp) {
      messages.push({
        language,
        message_type: "initial_outreach",
        subject: is.subject,
        message_body: is.body,
        follow_up_body: is.followUp,
      });
    }
    if (was.invitation !== is.invitation) {
      messages.push({ language, message_type: "invitation", message_body: is.invitation });
    }
  }
  if (messages.length) update.messages = messages;
  if (offersChanged(before, now)) {
    const amounts = figures(now.offers);
    update.offers = now.offers.map((o, index) => ({
      ...amounts[index],
      offer_description: o.description.trim(),
      eligibility_conditions: o.conditions,
    }));
  }
  return Object.keys(update).length > 1 ? update : null;
}

export const offersChanged = (before: CampaignForm, now: CampaignForm) =>
  JSON.stringify(before.offers) !== JSON.stringify(now.offers);

/** Fields the server refuses when they are empty. */
export function missing(form: CampaignForm): string[] {
  return [
    ...(Object.keys(TEXTS) as TextKey[]).filter((key) => !form.texts[key].trim()).map((key) => TEXTS[key]),
    ...(form.offers.some((o) => !o.description.trim()) ? ["Description of an offer"] : []),
  ];
}
