// These are the same pure models used by the existing Node contract tests.
// UMD exports are resolved from the module in tests, and the browser in Vite.
import * as itineraryModule from "../../../web/itinerary.js";
import * as layoutModule from "../../../web/quote-layout.js";
import * as lifecycleModule from "../../../web/ui-lifecycle.js";
import type {
  Itinerary,
  Quote,
  Job,
  PriceRow,
  Leg,
  RouteGroup,
  LegPrice,
  SeriesModel,
  SeriesPoint,
  RouteValidation,
  Trip,
} from "./types";

function resolve<T>(module: object, name: string): T {
  return (Reflect.get(module, "default") ??
    Reflect.get(
      typeof window === "undefined" ? globalThis : window,
      name,
    )) as T;
}
export const itinerary = resolve<{
  fromQuote(quote: Quote, job?: Partial<Job>): Itinerary;
  formatMinutes(minutes: number | null | undefined): string;
  dayOffset(date: string | null, base: string): number;
}>(itineraryModule, "FlightItinerary");
export const layout = resolve<{
  groups(legs: Leg[]): RouteGroup[];
  matches(row: { job: Job }, member: RouteGroup["members"][number]): boolean;
  sort(rows: PriceRow[], mode?: string): PriceRow[];
  comparePrices(
    a: number | null | undefined,
    b: number | null | undefined,
    descending?: boolean,
  ): number;
  lowestRow(rows: PriceRow[], summary?: LegPrice): PriceRow | null;
  quoteTarget(
    rows: PriceRow[],
    legs: Leg[],
    key: string,
  ): { row: PriceRow; group: RouteGroup; leg: number } | null;
  series(records: unknown[]): SeriesModel;
  nearest(points: SeriesPoint[], x: number): number;
}>(layoutModule, "QuoteLayout");
export const lifecycle = resolve<{
  readSidebarCollapsed(storage?: () => Storage): boolean;
  saveSidebarCollapsed(value: boolean, storage?: () => Storage): void;
  uniqueMessages(values: unknown[]): string[];
  routeValidation(trip?: Trip, fallback?: RouteValidation): RouteValidation;
}>(lifecycleModule, "UiLifecycle");
