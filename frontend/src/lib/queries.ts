import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo } from "react";
import { api } from "./api";
import type { Instrument, Meta, Overview, SettingsResponse, SimStatus, StrategyInfo } from "./types";

export function useStatus() {
  return useQuery({ queryKey: ["status"], queryFn: () => api.get<SimStatus>("/api/simulation/status"), refetchInterval: 15_000 });
}

export function useOverview() {
  return useQuery({ queryKey: ["overview"], queryFn: () => api.get<Overview>("/api/overview") });
}

export function useInstruments() {
  return useQuery({
    queryKey: ["instruments"],
    queryFn: () => api.get<{ instruments: Instrument[]; asset_classes: string[] }>("/api/instruments"),
    staleTime: 30_000,
  });
}

export function useStrategies() {
  return useQuery({
    queryKey: ["strategies"],
    queryFn: () => api.get<{ strategies: StrategyInfo[] }>("/api/strategies"),
    staleTime: 30_000,
  });
}

export function useSettings() {
  return useQuery({ queryKey: ["settings"], queryFn: () => api.get<SettingsResponse>("/api/settings"), staleTime: 60_000 });
}

export function useMeta() {
  return useQuery({ queryKey: ["meta"], queryFn: () => api.get<Meta>("/api/meta"), staleTime: Infinity });
}

/** Map of strategy key -> display name (includes "manual"). */
export function useStrategyNames(): Record<string, string> {
  const { data } = useStrategies();
  return useMemo(() => {
    const names: Record<string, string> = { manual: "Manual" };
    for (const s of data?.strategies ?? []) names[s.key] = s.name;
    return names;
  }, [data]);
}

type SimAction = "start" | "resume" | "pause" | "step" | "clear-emergency";

export function useSimulationAction() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (action: SimAction) => api.post<SimStatus>(`/api/simulation/${action}`),
    onSuccess: (status) => {
      client.setQueryData(["status"], status);
      void client.invalidateQueries({ queryKey: ["overview"] });
    },
  });
}

export function useEmergencyStop() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (reason: string) => api.post<SimStatus>("/api/simulation/emergency-stop", { reason }),
    onSuccess: (status) => {
      client.setQueryData(["status"], status);
      void client.invalidateQueries();
    },
  });
}
