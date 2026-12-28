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
  unverified: "Not verified yet",
  based_in: "Based in the area",
  serves: "Serves the area",
  // Evidence claims
  business_identity: "Who the business is",
  solar_services: "Solar work",
  geographic_presence: "Where it works",
  vendor_empanelment: "Official registration",
  operational_activity: "Recent activity",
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
