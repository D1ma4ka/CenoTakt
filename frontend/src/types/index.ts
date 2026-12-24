export type Amount = string | number;
export type Quote = { price: Amount; saving: Amount; explanation: string };
export type Forecast = {
  without_cashback?: { sales: string; profit: string };
  sales: string;
  sales_p10: string;
  sales_p90: string;
  profit: string;
  waste: string;
  cashback: string;
};
export type Lot = {
  forecast?: Forecast | null;
  risk_forecast?: Forecast | null;
  calculation?: {
    source: "synthetic" | "store" | "movements" | "fallback";
    fallback_reason?: string;
    sales_today?: number | null;
    history_days?: number;
    hour?: number;
    feedback?: number | null;
    cap: string;
    floor: string;
    ceiling: string;
  };
  lot?: string | null;
  recommendation: Recommendation;
  id: number;
  made: string;
  expires: string;
  days: number;
  base: Amount;
  cost: Amount;
  quantity: number;
  status: string;
  percent: Amount | null;
  sold: number | null;
  risk: number | null;
  reasons: string[];
  offer: Quote | null;
  bonus: Amount | null;
};
export type Product = {
  id: number;
  name: string;
  producer: string;
  pack: string | null;
  category: string;
  gtin: string;
  batches: Lot[];
};
export type Model = {
  id: string;
  name: string;
  description: string;
  version: string;
  params: Record<
    string,
    {
      label: string;
      default: Amount;
      low: Amount;
      high: Amount;
      integer: boolean;
    }
  >;
};
export type Rule = {
  model: string;
  enabled: boolean;
  params: Record<string, Amount>;
};
export type Plan = {
  floor: Amount;
  ceiling: Amount;
  cap: Amount;
  rules: Rule[];
};
export type Experiment = {
  base: Amount;
  cost: Amount;
  quantity: Amount;
  days: Amount;
  sold: Amount;
  baseline: Amount;
  plan: Plan;
};
export type Simulation = {
  series: { day: number; price: Amount; base: Amount; saving: Amount }[];
  quote: Quote;
  average: Amount;
  savings: Amount;
  avoided: Amount;
  revenue: Amount;
  margin: Amount;
  original: Amount;
};
export type Snapshot = {
  day: string;
  price: number;
  base: number;
  batches: number;
  expiring: number;
  savings: number;
  avoided: number;
};
export type Overview = {
  pricing_mode: Mode;
  counts: {
    skus: number;
    batches: number;
    units: number;
    expiring_batches: number;
    expired_batches: number;
  };
  today: string;
  observation: number;
  soon: number;
  products: Product[];
  plan: Plan;
  defaults: Plan;
  models: Model[];
  metrics: Omit<Snapshot, "day"> & {
    expiry: number[];
    discounts: number[];
    models: { name: string; value: number }[];
    dynamic: number;
    urgent: number;
    stock: number;
    net: number;
  };
  history: Snapshot[];
  integrations: Record<string, string>;
  scenarios: { id: number; name: string; experiment: Experiment }[];
  events: { id: number; message: string; at: string }[];
};
export type Scan = {
  conflict: boolean;
  mark: { gtin: string; serial: string; expiry: string | null };
  product_id: number | null;
  batch_id: number | null;
};
export type PublicLot = Pick<Product, "name" | "gtin" | "pack" | "category"> & {
  id: number;
  expires: string | null;
  days: number | null;
  reason: string | null;
  offer: {
    price: Amount;
    saving: Amount;
    percent: Amount;
    base: Amount;
    bonus: Amount;
  } | null;
};
export type Storefront = { offers: PublicLot[]; example: string | null };
export type Period = {
  start: string;
  end: string;
  gross: number;
  net: number;
  cashback: number;
  increment: number | null;
  baseline: number | null;
  recorded: number | null;
  difference: number | null;
  percent: number | null;
  missing_cost: boolean;
};
export type Report = Period & {
  store_share: number;
  uplift: number;
  series: Period[];
};
export type Session = {
  store: { id: number; name: string; address: string; slug: string };
  login: string;
  csrf_token: string;
};
export type Mode = "auto" | "rules";
export type Recommendation = { model: string; reasons: string[] } & (
  | { status: "unavailable"; price: null; saving: null }
  | { status: "ok" | "fallback"; price: string; saving: string }
);

export type AdviceEntry = {
  id: number;
  at: string;
  gtin: string;
  mode: Mode;
  applied_saving: string | null;
  recommendation: Recommendation;
  base: string;
  quantity: number;
  fallback_reason: string | null;
};
