export type BatteryUsage = { i: number; t: string; d: number; e: number; v: number };
export type BatteryRecord = { sn: string; fu: string; cc: number; n: number; u: BatteryUsage[] };
export type BatteryRead = {
  uid: string;
  battery: BatteryRecord;
  ndefHex: string;
  text: string | null;
  userAreaHex: string;
};
export type LastBattery = { uid: string | null; battery: BatteryRecord | null };
export type ReaderStatus = {
  readers: string[];
  cardPresent: boolean;
  uid: string | null;
  error: string | null;
};
export type SystemcoreStatus = {
  robotEnabled: { enabled: boolean | null; raw?: string; error?: string };
  robotService: { running: boolean | null; state?: string; substate?: string; pid?: number; error?: string };
  clock: { valid: boolean | null; source?: string | null; ntpSynced?: boolean; epochMs?: number; error?: string };
};
export type LastWrite = { status: "success" | "failed"; time: string; action: string; error: string | null };
export type ServiceStatus = {
  version: string;
  uptimeSeconds: number;
  authFailures: number;
  successfulWrites: number;
  lastWrite: LastWrite | null;
  writeInProgress: boolean;
  sessionId: number | null;
  sessionEnergyKj: number | null;
  minimumVoltageV: number | null;
  liveVoltageV: number | null;
  instantPowerW: number | null;
  energyDataAvailable: boolean;
  pendingWrite: boolean;
  automaticPendingWrite: boolean;
  queuedWrite: boolean;
  queuedCount: number;
  writesLastMinute: number;
  writeRateWarning: boolean;
  automaticTracking: boolean;
  writeCooldownSeconds: number;
  javaDriverConnected: boolean | null;
  driverExpectedVersion: string;
  driverReportedVersion: string | null;
  driverVersionMismatch: boolean;
  recoveryConflict: string | null;
  expectedTagUid: string | null;
  currentTagUid: string | null;
  tagSwapped: boolean;
  readerLight: { color: "off" | "green" | "amber" | "red"; mode: "off" | "solid" | "flash"; reason: string };
};
export type EventItem = { id: number; time: string; level: "info" | "success" | "warning" | "error"; message: string; component: string };
export type Settings = { readerSelection: string; verifyWrites: boolean; logging: "normal" | "debug"; operatingMode: "management" | "automatic"; writeOnDisable: boolean; writeOnBoot: boolean; enforceDriverVersion: boolean };
export type SettingsResponse = { settings: Settings; capabilities: Record<string, boolean> };

export const batteryStatusNames = ["Normal", "Practice", "Scrap", "Other"];
export type TimeMode = "utc" | "local";

export function formatBatteryTime(value: string | null | undefined, mode: TimeMode = "utc"): string {
  if (!value || value === "0000000000") return "Time untrusted";
  if (!/^\d{10}$/.test(value)) return value;
  const year = 2000 + Number(value.slice(0, 2));
  const date = new Date(Date.UTC(year, Number(value.slice(2, 4)) - 1, Number(value.slice(4, 6)), Number(value.slice(6, 8)), Number(value.slice(8, 10))));
  return Number.isNaN(date.valueOf()) ? value : date.toLocaleString("en-US", {
    ...(mode === "utc" ? { timeZone: "UTC" } : {}),
    year: "numeric", month: "short", day: "numeric",
    hour: "numeric", minute: "2-digit", timeZoneName: "short",
  });
}

export function formatClockTime(value: Date | string, mode: TimeMode): string {
  const date = value instanceof Date ? value : new Date(value);
  return Number.isNaN(date.valueOf()) ? String(value) : date.toLocaleTimeString(undefined, {
    hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false,
    ...(mode === "utc" ? { timeZone: "UTC" } : {}),
  });
}
