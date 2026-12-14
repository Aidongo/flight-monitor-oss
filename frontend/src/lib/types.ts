export interface Location {
  name: string;
  airports: string[];
  timezone: string;
}
export type LocationValue = Location | string;
export interface TimeWindow {
  label: string;
  start: number;
  end: number;
}
export interface Leg {
  label: string;
  date: string;
  origins: LocationValue[];
  destinations: LocationValue[];
  windows: TimeWindow[];
  stops: number[];
}
export interface TripConfig {
  title?: string;
  adults: number;
  cabin: string;
  currency: string;
  legs: Leg[];
  data_source?: string;
}
export interface Job {
  key: string;
  leg_index: number;
  leg_label: string;
  origin: LocationValue;
  destination: LocationValue;
  date: string;
  window: TimeWindow;
  stops: number;
  adults: number;
  cabin: string;
  [key: string]: unknown;
}
export interface Quote {
  price_minor?: number;
  airline?: string;
  flight_number?: string;
  departure_date?: string;
  departure_time?: string;
  arrival_date?: string;
  arrival_time?: string;
  origin_airport?: string;
  destination_airport?: string;
  duration_minutes?: number;
  stops?: number;
  tax_included?: boolean | null;
  baggage?: unknown;
  price_basis?: string;
  price_kind?: string;
  provider?: string;
  channel?: string;
  source?: string;
  fetched_at?: string;
  queried_at?: string;
  booking_url?: string;
  stopover_count?: number | null;
  visible_promotion_price_minor?: number;
  [key: string]: unknown;
}
export type RecordValue = Record<string, unknown>;
export interface Observation {
  id?: number;
  status: string;
  job: Job;
  price_minor?: number | null;
  quote?: Quote | null;
  observed_at?: string;
  error?: string;
  flights?: Quote[];
  provider_status?: RecordValue[];
  provider_routing?: {
    primary?: string;
    switched?: boolean;
    [key: string]: unknown;
  };
  [key: string]: unknown;
}
export interface HistoricalPrice {
  price_minor: number;
  quote?: Quote;
  first_seen_at?: string;
  [key: string]: unknown;
}
export interface PriceRow {
  job: Job;
  current?: Observation | null;
  historical?: HistoricalPrice | null;
  candidates?: Quote[];
}
export interface Message {
  message?: string;
  code?: string;
  origin?: string;
  destination?: string;
  date?: string;
  leg_index?: number;
  [key: string]: unknown;
}
export interface RouteValidation {
  status: string;
  revision?: number;
  can_enable: boolean;
  stale?: boolean;
  results: RecordValue[];
  errors: (Message | string)[];
  warnings: (Message | string)[];
  checked_at?: string;
  completed_at?: string;
  started_at?: string;
  evidence_source?: string;
  progress?: { total?: number; completed?: number };
  [key: string]: unknown;
}
export interface Run {
  id: string;
  status: string;
  started_at?: string;
  job_total?: number;
  job_done?: number;
  processed_count?: number;
  quote_count?: number;
  uncovered_count?: number;
  low_count?: number;
  error_count?: number;
  failed_count?: number;
  fallback_count?: number;
  observations?: Observation[];
}
export interface LegPrice {
  leg_index: number;
  current_min_price_minor?: number | null;
  historical_min_price_minor?: number | null;
  quote?: Quote;
  observed_at?: string;
  expired?: boolean;
}
export interface Trip {
  id: string;
  title: string;
  config: TripConfig;
  status: string;
  revision: number;
  current_revision?: number;
  is_historical?: boolean;
  data_source?: string;
  bucket_count?: number;
  next_run_at?: string;
  last_run_at?: string;
  last_error?: string;
  running?: boolean;
  deleted_at?: string;
  latest_run?: Run;
  route_validation?: RouteValidation;
  summary?: {
    leg_prices?: LegPrice[];
    historical_count?: number;
    new_low_count?: number;
    active_bucket_count?: number;
  };
}
export interface NotificationEvent {
  job: Job;
  quote?: Quote;
  price_minor: number;
  previous_price_minor?: number;
}
export interface Notification {
  id: number;
  revision?: number;
  status: string;
  created_at?: string;
  error?: string;
  channel_labels?: string[];
  payload?: {
    title?: string;
    trip_title?: string;
    revision?: number;
    events?: NotificationEvent[];
  };
}
export interface Settings {
  channels?: Record<string, RecordValue>;
  providers?: Record<string, RecordValue>;
  source_labels?: Record<string, string>;
  reason_labels?: Record<string, string>;
  supported_adults?: number[];
  supported_cabins?: string[];
  supported_stops?: number[];
  data_source?: string;
  adapter_label?: string;
  primary_provider?: string;
  backup_provider?: string;
  interval_seconds?: number;
  query_deferred?: boolean;
  query_error?: string;
  [key: string]: unknown;
}
export interface State {
  now?: string;
  settings: Settings;
  trips: Trip[];
  notifications: Notification[];
}
export interface Catalog {
  cities: Location[];
  windows: TimeWindow[];
}
export interface Detail {
  trip: Trip;
  prices: PriceRow[];
  revisions: { revision: number; data_source: string }[];
  route_validation?: RouteValidation;
  notifications?: Notification[];
}
export interface PageData {
  page: number;
  total_pages: number;
  total: number;
  rounds?: Run[];
  items?: Notification[];
}
export interface Timestamp {
  date: string;
  time: string;
  timezone: string;
  value: string;
  instant: number;
}
export interface Itinerary {
  status: string;
  totalMinutes: number | null;
  flightMinutes: number | null;
  waitMinutes: number | null;
  legs: {
    flight?: string;
    airline?: string;
    origin: string;
    destination: string;
    departure: Timestamp | null;
    arrival: Timestamp | null;
    minutes: number | null;
  }[];
  connections: {
    airport: string;
    arrival: Timestamp | null;
    departure: Timestamp | null;
    minutes: number | null;
    overnight: boolean;
  }[];
  parts: { type: string; minutes: number }[];
}
export interface RouteGroup {
  id: string;
  origin: LocationValue;
  destination: LocationValue;
  members: {
    leg: number;
    origin: LocationValue;
    destination: LocationValue;
    date: string;
    label: string;
  }[];
}
export interface SeriesPoint {
  observed_at: string;
  price_minor: number | null;
  status: string;
  provider_label?: string;
  x: number;
  y: number | null;
}
export interface SeriesModel {
  points: SeriesPoint[];
  validCount: number;
  low: number;
  high: number;
  path: string;
}
export interface SeriesData {
  points: (Observation & { observed_at: string })[];
  has_more?: boolean;
}
export interface Preview {
  valid: boolean;
  can_enable?: boolean;
  needs_route_validation?: boolean;
  errors: Message[];
  warnings: Message[];
  bucket_count: number;
  route_count: number;
  change?: {
    new_baseline?: boolean;
    changes_labels?: boolean;
    will_pause?: boolean;
  };
}
