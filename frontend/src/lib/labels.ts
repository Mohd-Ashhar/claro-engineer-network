import { humanize } from "@/lib/format";

const LABELS: Record<string, string> = {
  solar_epc: "Solar EPC company",
  solar_contractor: "Solar contractor",
  installation_agency: "Installation agency",
  maintenance_agency: "Maintenance agency",
  equipment_installer: "Equipment installer",
  engineering_firm: "Engineering firm",
  solar_installer: "Solar installer",
  solar_maintenance: "Solar maintenance",
  government_empanelled: "Government empanelled",
  business_directory: "Business directory",
  en: "English",
  te: "Telugu",
};

export const label = (key: string) => LABELS[key] ?? humanize(key);
