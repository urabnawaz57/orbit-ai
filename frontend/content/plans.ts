export const FX_PKR_PER_USD = 280;
export const EXTRA_SCAN = { usd: 0.02, pkr: 5 };
export interface Plan { id: string; name: string; usd: number; pkr: number; scans: number; period: "lifetime" | "mo" | "yr"; }
export const PLANS: Plan[] = [
  { id: "free", name: "Starter", usd: 0, pkr: 0, scans: 50, period: "lifetime" },
  { id: "basic", name: "Basic", usd: 2, pkr: 550, scans: 150, period: "mo" },
  { id: "pro", name: "Pro", usd: 5, pkr: 1400, scans: 400, period: "mo" },
  { id: "business", name: "Business", usd: 12, pkr: 3350, scans: 1000, period: "mo" },
  { id: "annual_pro", name: "Pro Annual", usd: 50, pkr: 14000, scans: 4800, period: "yr" },
];
export const PLAN_FEATURES = [
  "Invoice + Packing List + B/L cross-match (56 checks)",
  "QR + SHA-256 verified PDF report",
  "Per-account rule on/off controls",
  "Analysis history & dashboard",
  "In-app support",
];
export const PAY_METHODS = [
  { id: "Meezan", label: "Meezan Bank", scope: "local", note: "Transfer to our Meezan account (IBAN shared after submit), then enter TID + screenshot." },
  { id: "JazzCash", label: "JazzCash", scope: "local", note: "Send to our JazzCash number (shared after submit), then enter TID + screenshot." },
  { id: "Payoneer", label: "Payoneer (International)", scope: "intl", note: "We email you a Payoneer payment request; pay by card from any country (incl. India). Enter the reference ID + screenshot." },
  { id: "SWIFT", label: "Bank Wire / Wise (International)", scope: "intl", note: "We share our Meezan IBAN + SWIFT (MEZNPKKA); pay via Wise or SWIFT wire. Enter the reference ID + screenshot." },
  { id: "WU", label: "Western Union / MoneyGram", scope: "intl", note: "Send to our name/city (shared after submit); enter the control number + screenshot." },
];
