import { ApiError } from "@/lib/api/client";

export type Language = "en" | "te";

export const LANGUAGES: Record<Language, string> = { en: "English", te: "తెలుగు" };

/** The names of the places and the form are translated here. The Telugu texts still need a reader's check. */
const en = {
  title: "Join the Claro Energy partner network",
  invitation: "Your invitation",
  offers: "What partners can get",
  offersNote: "Offers apply once Claro has confirmed your registration.",
  descriptionNote: "",
  atMost: (count: number) => `For at most ${count} engineers`,
  taken: "All places are taken",
  register: "Register",
  required: "Everything is required unless it says optional.",
  fullName: "Full name",
  fullNameHint: "Only Claro staff can see it.",
  displayName: "Leaderboard name",
  displayNameHint: "Everyone can see it. It does not have to be your real name.",
  businessName: "Business name (optional)",
  memberType: "You are",
  memberTypes: {
    engineer: "An engineer or technician",
    contractor: "A contractor",
    agency: "An installation or maintenance agency",
  },
  choose: "Choose",
  district: "District",
  state: "State",
  places: {} as Record<string, string>,
  years: "Years of experience",
  solar: "I have worked on solar installation or maintenance",
  services: "Services you offer (optional)",
  privacy: "Privacy notice",
  sending: "Registering…",
  done: (name: string) => `You have joined, ${name}`,
  points: (count: number) => `${count} points`,
  reasons: {
    joined: "Joining the network",
    solar_experience: "Solar experience",
    multiple_services: "Two or more services",
  },
  leaderboard: "See the leaderboard",
  loading: "Loading",
  again: "Try again",
  errors: {
    full_name: "Enter your full name.",
    display_name: "Enter a name with 2 to 40 characters.",
    business_name: "Use at most 160 characters.",
    member_type: "Choose one.",
    years_experience: "Enter a whole number from 0 to 60.",
    consent: "To register, you have to agree to this.",
  },
  problems: {
    invitation_not_found: "This invitation does not work. The link may be incomplete or no longer open. Ask the person who sent it to you.",
    consent_outdated: "The privacy notice has changed. Read it again and agree to it.",
    outside_area: "Registration is open only for Warangal and Hanamkonda.",
    contact_info_rejected: "Leave out phone numbers, email addresses and ID numbers.",
    submission_used: "Reload the page and send the form again.",
    too_many_requests: "There were too many attempts. Wait a minute and try again.",
  } as Record<string, string>,
  otherProblem: "This did not work. Check your connection and try again.",
};

const te: typeof en = {
  title: "క్లారో ఎనర్జీ భాగస్వాముల నెట్‌వర్క్‌లో చేరండి",
  invitation: "మీకు ఆహ్వానం",
  offers: "భాగస్వాములకు లభించేవి",
  offersNote: "క్లారో మీ నమోదును నిర్ధారించిన తర్వాత ఆఫర్లు వర్తిస్తాయి.",
  descriptionNote: "ఆఫర్ల వివరణ ఆంగ్లంలో మాత్రమే ఉంది.",
  atMost: (count) => `గరిష్ఠంగా ${count} మంది ఇంజనీర్లకు`,
  taken: "అన్ని స్థానాలు నిండిపోయాయి",
  register: "నమోదు చేసుకోండి",
  required: "‘తప్పనిసరి కాదు’ అని ఉన్నవి తప్ప మిగతావన్నీ పూరించాలి.",
  fullName: "పూర్తి పేరు",
  fullNameHint: "ఇది క్లారో సిబ్బందికి మాత్రమే కనిపిస్తుంది.",
  displayName: "లీడర్‌బోర్డ్ పేరు",
  displayNameHint: "ఇది అందరికీ కనిపిస్తుంది. మీ అసలు పేరే ఇవ్వాల్సిన అవసరం లేదు.",
  businessName: "వ్యాపారం పేరు (తప్పనిసరి కాదు)",
  memberType: "మీరు",
  memberTypes: {
    engineer: "ఇంజనీర్ లేదా టెక్నీషియన్",
    contractor: "కాంట్రాక్టర్",
    agency: "ఇన్‌స్టాలేషన్ లేదా నిర్వహణ సంస్థ",
  },
  choose: "ఎంచుకోండి",
  district: "జిల్లా",
  state: "రాష్ట్రం",
  places: { Warangal: "వరంగల్", Hanamkonda: "హనుమకొండ", Telangana: "తెలంగాణ" },
  years: "ఎన్ని సంవత్సరాల అనుభవం",
  solar: "నేను సోలార్ ఇన్‌స్టాలేషన్ లేదా నిర్వహణ పని చేశాను",
  services: "మీరు అందించే సేవలు (తప్పనిసరి కాదు)",
  privacy: "గోప్యతా నోటీసు",
  sending: "నమోదు అవుతోంది…",
  done: (name) => `${name}, మీ నమోదు పూర్తయింది`,
  points: (count) => `${count} పాయింట్లు`,
  reasons: {
    joined: "నెట్‌వర్క్‌లో చేరినందుకు",
    solar_experience: "సోలార్ అనుభవం",
    multiple_services: "రెండు లేదా అంతకంటే ఎక్కువ సేవలు",
  },
  leaderboard: "లీడర్‌బోర్డ్ చూడండి",
  loading: "లోడ్ అవుతోంది",
  again: "మళ్లీ ప్రయత్నించండి",
  errors: {
    full_name: "మీ పూర్తి పేరు రాయండి.",
    display_name: "2 నుండి 40 అక్షరాల పేరు రాయండి.",
    business_name: "160 అక్షరాలకు మించకూడదు.",
    member_type: "ఒకటి ఎంచుకోండి.",
    years_experience: "0 నుండి 60 లోపు పూర్ణ సంఖ్య రాయండి.",
    consent: "నమోదు కోసం మీరు దీనికి అంగీకరించాలి.",
  },
  problems: {
    invitation_not_found: "ఈ ఆహ్వానం పని చేయడం లేదు. లింక్ అసంపూర్తిగా ఉండవచ్చు లేదా ఇప్పుడు అందుబాటులో లేకపోవచ్చు. మీకు పంపిన వ్యక్తిని అడగండి.",
    consent_outdated: "గోప్యతా నోటీసు మారింది. మళ్లీ చదివి అంగీకరించండి.",
    outside_area: "వరంగల్, హనుమకొండ జిల్లాల వారికి మాత్రమే నమోదు అందుబాటులో ఉంది.",
    contact_info_rejected: "ఫోన్ నంబర్లు, ఇమెయిల్ చిరునామాలు, గుర్తింపు సంఖ్యలు రాయకండి.",
    submission_used: "పేజీని రీలోడ్ చేసి ఫారమ్‌ను మళ్లీ పంపండి.",
    too_many_requests: "చాలా సార్లు ప్రయత్నించారు. ఒక నిమిషం ఆగి మళ్లీ ప్రయత్నించండి.",
  },
  otherProblem: "ఇది పని చేయలేదు. మీ కనెక్షన్ చూసుకుని మళ్లీ ప్రయత్నించండి.",
};

export type Texts = typeof en;
export const TEXTS: Record<Language, Texts> = { en, te };

export const problemText = (error: Error, t: Texts) =>
  (error instanceof ApiError && t.problems[error.code]) || t.otherProblem;
