// Read-only mode (plan 7.6): set from the system status / queue responses; pages disable every change.
import { createContext, useContext } from "react";
import type { ReadOnlyInfo } from "./api/types";

export const ReadOnlyContext = createContext<ReadOnlyInfo | null>(null);

export function useReadOnly(): ReadOnlyInfo | null {
  return useContext(ReadOnlyContext);
}

export const READ_ONLY_HINT = "Read-only: the database is unavailable. Changes are disabled until it recovers.";
