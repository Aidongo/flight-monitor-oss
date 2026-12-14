import { createContext, useContext } from "react";
import type { Catalog, Settings, State, Trip } from "./types";
import type { Navigation } from "./navigation";
export interface AppContextValue {
  state: State;
  settings: Settings;
  catalog: Catalog;
  navigation: Navigation;
  refreshKey: number;
  refresh(): void;
  notify(message: string): void;
  navigate(value: Navigation): void;
  edit(trip?: Trip): void;
  remove(trip: Trip): void;
  action(trip: Trip, action: string): Promise<void>;
  pending: Set<string>;
}
export const AppContext = createContext<AppContextValue | null>(null);
export function useApp() {
  const value = useContext(AppContext);
  if (!value) throw new Error("App context unavailable");
  return value;
}
