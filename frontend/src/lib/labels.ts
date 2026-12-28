import { humanize } from "@/lib/format";

const LABELS: Record<string, string> = {
  solar_epc: "Solar EPC company",
  solar_contractor: "Solar contractor",
  installation_agency: "Installation agency",
  maintenance_agency: "Maintenance agency",
  equipment_installer: "Equipment installer",
  maintenance_provider: "Maintenance provider",
  independent_business: "Independent business",
  unknown: "Type not stated",
  engineering_firm: "Engineering firm",
  solar_installer: "Solar installer",
  solar_maintenance: "Solar maintenance",
  government_empanelled: "Government empanelled",
  business_directory: "Business directory",
  unverified: "Not checked yet",
  based_in: "Based in the area",
  serves: "Serves the area",
  // Evidence claims
  business_identity: "Who the business is",
  solar_services: "Solar work",
  geographic_presence: "Where it works",
  vendor_empanelment: "Official registration",
  operational_activity: "Recent activity",
  experience: "Experience",
  // What does not add up
  different_registrations: "Two registration numbers",
  number_of_another_firm: "Registration number of another firm",
  second_website: "More than one website",
  closed_or_barred: "Closed or barred",
  possible_duplicate: "Possible duplicate",
  // Results of the steps in the log
  possible_matches: "Possible matches, not counted",
  dropped_other_name: "Left out, other name",
  dropped_not_the_same_place: "Left out, firm in another place",
  dropped_source_not_accepted: "Left out, source about another firm",
  dropped_quote_not_on_page: "Left out, quote not on the page",
  dropped_not_recent_work: "Left out, not recent work",
  dropped_no_number_stated: "Left out, no number stated",
  dropped_place_not_in_area: "Left out, place outside the area",
  dropped_closure_not_stated: "Left out, closure not stated",
  dropped_source_changed: "Left out, source changed",
  // Source kinds
  official_register: "Official register",
  company_website: "Business website",
  directory: "Directory",
  news: "News",
  other: "Other website",
  // Identifiers
  tgredco_registration: "TGREDCO registration",
  cin: "Company number (CIN)",
  llpin: "LLP number (LLPIN)",
  web_domain: "Website domain",
  en: "English",
  te: "Telugu",
};

export const label = (key: string) => LABELS[key] ?? humanize(key);
