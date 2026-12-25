"use client";

import Link from "next/link";
import { Activity, AlertTriangle, BatteryCharging, Check, CircleDashed, Clock3, Cpu, Gauge, History, Lightbulb, LockKeyhole, Radio, RefreshCw, Usb, Zap } from "lucide-react";
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { ApiRequestError, getJson } from "@/lib/api";
import { useTimeDisplay } from "@/lib/time-display";
import type { BatteryRead, EventItem, LastBattery, ReaderStatus, ServiceStatus, SystemcoreStatus } from "@/lib/types";
import { batteryStatusNames, formatBatteryTime, formatClockTime } from "@/lib/types";

type Tone = "good" | "warn" | "bad" | "neutral";

function Signal({ label, value, detail, tone = "neutral", icon }: { label: string; value: string; detail?: string; tone?: Tone; icon: ReactNode }) {
  return <div className="signal-card"><span className={`signal-icon ${tone}`}>{icon}</span><div className="signal-copy"><span className="signal-label">{label}</span><strong>{value}</strong>{detail && <small>{detail}</small>}</div><span className={`signal-dot ${tone}`} /></div>;
}

export default function StatusPage() {
  const { mode } = useTimeDisplay();
  const [reader, setReader] = useState<ReaderStatus | null>(null);
  const [system, setSystem] = useState<SystemcoreStatus | null>(null);
  const [service, setService] = useState<ServiceStatus | null>(null);
  const [battery, setBattery] = useState<LastBattery | null>(null);
  const [batteryCached, setBatteryCached] = useState(false);
  const [batteryError, setBatteryError] = useState<string | null>(null);
  const [invalidTag, setInvalidTag] = useState(false);
  const [events, setEvents] = useState<EventItem[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [updated, setUpdated] = useState<Date | null>(null);
  const [refreshing, setRefreshing] = useState(false);

  const refresh = useCallback(async () => {
    setRefreshing(true);
    const results = await Promise.allSettled([
      getJson<ReaderStatus>("/api/status"),
      getJson<SystemcoreStatus>("/api/systemcore/status"),
      getJson<ServiceStatus>("/api/service/status"),
      getJson<{ events: EventItem[] }>("/api/events"),
      getJson<LastBattery>("/api/battery/last"),
    ]);
    const [readerResult, systemResult, serviceResult, eventsResult, lastResult] = results;
    if (readerResult.status === "fulfilled") {
      setReader(readerResult.value);
      if (readerResult.value.cardPresent) {
        try {
          const record = await getJson<BatteryRead>("/api/battery/read");
          setBattery(record);
          setBatteryCached(false);
          setBatteryError(null);
          setInvalidTag(false);
        } catch (cause) {
          setBattery(null);
          setBatteryCached(false);
          setBatteryError(cause instanceof Error ? cause.message : "Could not read tag");
          setInvalidTag(cause instanceof ApiRequestError && cause.code === "invalid_battery_tag");
        }
      } else {
        setBattery(lastResult.status === "fulfilled" && lastResult.value.battery ? lastResult.value : null);
        setBatteryCached(lastResult.status === "fulfilled" && Boolean(lastResult.value.battery));
        setBatteryError(null);
        setInvalidTag(false);
      }
    } else {
      setReader(null);
      setBattery(lastResult.status === "fulfilled" && lastResult.value.battery ? lastResult.value : null);
      setBatteryCached(lastResult.status === "fulfilled" && Boolean(lastResult.value.battery));
      setInvalidTag(false);
    }
    setSystem(systemResult.status === "fulfilled" ? systemResult.value : null);
    setService(serviceResult.status === "fulfilled" ? serviceResult.value : null);
    if (eventsResult.status === "fulfilled") setEvents(eventsResult.value.events);
    setError(serviceResult.status === "rejected" ? "The Battery Tag service is unreachable." : null);
    setUpdated(new Date());
    setRefreshing(false);
  }, []);

  useEffect(() => {
    let busy = false;
    const tick = async () => { if (busy) return; busy = true; try { await refresh(); } finally { busy = false; } };
    void tick();
    const timer = window.setInterval(tick, 3000);
    return () => window.clearInterval(timer);
  }, [refresh]);

  const showingCached = batteryCached && reader?.cardPresent !== true;
  const record = reader?.cardPresent && battery?.uid !== reader.uid ? null : battery?.battery;
  const minVoltage = record?.u.map(item => Number(item.v)).filter(value => Number.isFinite(value) && value > 0).reduce((min, value) => Math.min(min, value), Infinity);
  const measuredMinimum = service?.minimumVoltageV && service.minimumVoltageV > 0 ? service.minimumVoltageV : null;
  const minVoltageText = measuredMinimum ? `${measuredMinimum.toFixed(2)} V` : minVoltage === undefined || minVoltage === Infinity ? "—" : `${minVoltage.toFixed(2)} V`;
  const lastWrite = service?.lastWrite;
  const hasReader = Boolean(reader?.readers.length);
  const light = service?.readerLight;
  const noTagLight = hasReader && reader?.cardPresent === false;
  const lightLabel = !light ? "Checking" : light.mode === "off" ? "Off"
    : noTagLight && light.mode === "flash" ? `${light.color === "red" ? "Fast" : "Slow"} amber / red pulse`
    : noTagLight && light.mode === "solid" && light.color === "red" ? "Solid red · idle"
    : `${light.mode === "flash" ? "Flashing" : "Solid"} ${light.color}`;
  const lightTone = light?.color === "red" && !(noTagLight && light.mode === "solid") ? "bad"
    : light?.color === "amber" ? "warn" : light?.color === "green" ? "good" : "neutral";
  const robotEnabled = system?.robotEnabled.enabled;
  const robotRunning = system?.robotService.running;
  const clockValid = system?.clock.valid;

  return <>
    <div className="page-heading"><div><div className="eyebrow">OVERVIEW</div><h1>Status</h1><p>Live battery, reader, and robot signals.</p></div><button className="ghost-button" type="button" onClick={() => void refresh()} disabled={refreshing}><RefreshCw size={16} className={refreshing ? "spin" : ""} /> Refresh</button></div>
    {error && <div className="notice danger"><AlertTriangle size={18}/><div><strong>Service unavailable</strong><span>{error} Check the package and services in SystemCore.</span></div></div>}
    {service?.tagSwapped && <div className="notice danger" role="alert"><AlertTriangle size={18}/><div><strong>Battery tag swapped since boot</strong><span>Expected UID {service.expectedTagUid}; found {service.currentTagUid}. Writes are blocked. <Link href="/battery-tag/">Open Battery Tag to override</Link>.</span></div></div>}
    {service?.recoveryConflict && <div className="notice warning" role="alert"><AlertTriangle size={18}/><div><strong>Previous usage recovery skipped</strong><span>{service.recoveryConflict}.</span></div></div>}
    {service?.driverVersionMismatch && <div className="notice danger" role="alert"><AlertTriangle size={18}/><div><strong>Robot driver version mismatch</strong><span>Robot driver {service.driverReportedVersion ?? "missing"}; service {service.driverExpectedVersion}. Deploy the matching project from Help. Robot measurements are being ignored.</span></div></div>}
    {(service?.queuedWrite || service?.writeRateWarning) && <div className="notice warning" role="status"><AlertTriangle size={18}/><div><strong>{service.queuedWrite ? `${service.queuedCount} tag write${service.queuedCount === 1 ? "" : "s"} queued` : "High tag write activity"}</strong><span>{service.queuedWrite ? reader?.cardPresent === false ? "Tag removed. The newest record will stay queued until the same battery tag returns and the robot is disabled." : service.writeCooldownSeconds > 0 ? `The newest record is ready for the same tag when the robot is disabled; next write slot in ${Math.ceil(service.writeCooldownSeconds)}s.` : "The newest record will be written as soon as the same tag is present, the robot is disabled, and the reader is free." : `${service.writesLastMinute} write attempts in the past minute.`}{service.writeRateWarning && service.queuedWrite ? ` ${service.writesLastMinute} write attempts in the past minute.` : ""}</span></div></div>}
    {batteryError && reader?.cardPresent && <div className="notice warning"><AlertTriangle size={18}/><div><strong>{invalidTag ? "Not an initialized battery tag" : "Tag detected, record unavailable"}</strong><span>{batteryError}{invalidTag ? "." : ". Check the reader and try again."}</span></div></div>}

    <section className="hero-card">
      <div className="hero-top"><div className="hero-kicker"><span className="hero-kicker-dot" /> {showingCached ? "LAST KNOWN BATTERY" : "BATTERY ON READER"}</div><span className={`status-pill ${showingCached ? "neutral" : record ? (record.n === 0 ? "good" : record.n === 2 ? "bad" : "warn") : "neutral"}`}>{showingCached ? `Tag removed · ${record ? batteryStatusNames[record.n] ?? "Unknown" : "Last known"}` : record ? batteryStatusNames[record.n] ?? "Unknown" : reader?.cardPresent ? invalidTag ? "Not a battery tag" : "Record unavailable" : "No tag"}</span></div>
      <div className="hero-main"><div><div className="hero-label">Battery serial number</div><div className="hero-serial">{record?.sn || "—"}</div><div className="hero-caption">{record ? `${showingCached ? `Last known UID ${battery?.uid} · ` : ""}First use ${formatBatteryTime(record.fu, mode)}` : reader?.cardPresent ? `UID ${reader.uid}` : "Place a battery tag on the NFC reader"}</div></div><div className="hero-battery-art"><BatteryCharging size={76} strokeWidth={1.15}/></div></div>
      <div className="metric-grid">
        <div className="metric"><span>Charge cycles</span><strong>{record ? record.cc : "—"}</strong><small>{showingCached ? "Last read from tag" : "Recorded on tag"}</small></div>
        <div className="metric"><span>Minimum voltage</span><strong>{minVoltageText}</strong><small>{measuredMinimum ? "Current session" : "From stored usage"}</small></div>
        <div className="metric"><span>Session energy</span><strong>{service?.sessionEnergyKj === null || service?.sessionEnergyKj === undefined || !service?.energyDataAvailable ? "—" : `${service.sessionEnergyKj} kJ`}</strong><small>{service?.energyDataAvailable ? "Robot supplied" : "No energy data"}</small></div>
      </div>
    </section>

    <div className="section-heading"><div><h2>System health</h2><p>Connection and tracking signals from this device.</p></div><span className="updated-label">{updated ? `Updated ${formatClockTime(updated, mode)}` : "Connecting…"}</span></div>
    <div className="signal-grid">
      <Signal icon={<Usb size={20}/>} label="NFC reader" value={hasReader ? reader!.readers[0] : "Not connected"} detail={reader?.readers.length && reader.readers.length > 1 ? `${reader.readers.length} readers available` : reader?.error ?? undefined} tone={hasReader ? "good" : "bad"}/>
      <Signal icon={<Lightbulb size={20}/>} label="Reader light" value={lightLabel} detail={light?.reason} tone={lightTone}/>
      <Signal icon={<Radio size={20}/>} label="Battery tag" value={reader?.cardPresent ? "Present" : "Not present"} detail={reader?.uid ? `UID ${reader.uid}` : showingCached ? `Last known UID ${battery?.uid}` : "Waiting for tag"} tone={reader?.cardPresent ? "good" : "neutral"}/>
      <Signal icon={<Activity size={20}/>} label="Robot state" value={robotEnabled === true ? "Enabled" : robotEnabled === false ? "Disabled" : "Unknown"} detail={system?.robotEnabled.error} tone={robotEnabled === null || robotEnabled === undefined ? "warn" : "neutral"}/>
      <Signal icon={<Cpu size={20}/>} label="Robot code" value={robotRunning === true ? "Running" : robotRunning === false ? "Stopped" : "Unknown"} detail={system?.robotService.error} tone={robotRunning === true ? "good" : robotRunning === false ? "warn" : "neutral"}/>
      <Signal icon={<CircleDashed size={20}/>} label="Robot driver" value={service?.driverVersionMismatch ? "Version mismatch" : service?.javaDriverConnected === true ? "Connected" : service?.javaDriverConnected === false ? "Disconnected" : "Not configured"} detail={service?.driverVersionMismatch ? `${service.driverReportedVersion ?? "Missing"} · expected ${service.driverExpectedVersion}` : "Optional for tag management"} tone={service?.driverVersionMismatch ? "bad" : service?.javaDriverConnected ? "good" : "neutral"}/>
      <Signal icon={<Zap size={20}/>} label="Energy data source" value={service?.energyDataAvailable ? (service?.instantPowerW != null ? "Robot power" : "Robot energy") : "Unavailable"} detail={service?.energyDataAvailable ? "Via NetworkTables" : "No energy measurements"} tone={service?.energyDataAvailable ? "good" : "neutral"}/>
      <Signal icon={<Clock3 size={20}/>} label="System time" value={clockValid === true ? "Valid" : clockValid === false ? "Untrusted" : "Unknown"} detail={system?.clock.source ? `Source: ${system.clock.source}` : system?.clock.error} tone={clockValid === true ? "good" : "warn"}/>
      <Signal icon={<Check size={20}/>} label="Last tag write" value={lastWrite ? (lastWrite.status === "success" ? "Successful" : "Failed") : "None yet"} detail={lastWrite ? `${lastWrite.action} · ${formatClockTime(lastWrite.time, mode)}` : "This service session"} tone={lastWrite ? (lastWrite.status === "success" ? "good" : "bad") : "neutral"}/>
      <Signal icon={<History size={20}/>} label="Pending write" value={service?.writeInProgress ? "In progress" : service?.queuedWrite ? "Queued" : service?.pendingWrite ? "Pending" : "None"} detail={service?.writeCooldownSeconds ? `Next write in ${Math.ceil(service.writeCooldownSeconds)}s` : service?.automaticTracking ? "Ready" : "Manual writes only"} tone={service?.writeInProgress || service?.pendingWrite ? "warn" : "neutral"}/>
    </div>

    <div className="detail-row">
      <section className="panel compact"><div className="panel-title"><LockKeyhole size={17}/><h2>Diagnostics</h2></div><div className="stat-pairs"><div><span>Authentication failures</span><strong>{service?.authFailures ?? "—"}</strong></div><div><span>Successful writes</span><strong>{service?.successfulWrites ?? "—"}</strong></div><div><span>Writes · last minute</span><strong>{service?.writesLastMinute ?? "—"}</strong></div><div><span>Package version</span><strong>{service?.version ?? "—"}</strong></div><div><span>Current session ID</span><strong>{service?.sessionId ?? "—"}</strong></div><div><span>Live voltage</span><strong>{service?.liveVoltageV == null ? "—" : `${service.liveVoltageV.toFixed(2)} V`}</strong></div><div><span>Instantaneous power</span><strong>{service?.instantPowerW == null ? "—" : `${service.instantPowerW} W`}</strong></div></div></section>
      <section className="panel events-panel"><div className="panel-title"><Gauge size={17}/><h2>Live diagnostics</h2><span className="live-chip"><span/>LIVE</span></div><div className="events-list" aria-live="polite">{events.length ? events.slice(0, 12).map(event => <div className="event" key={event.id}><time>{formatClockTime(event.time, mode)}</time><span className={`event-marker ${event.level}`}/><span>{event.message}</span></div>) : <div className="empty-events">Events will appear here as the reader and robot state change.</div>}</div></section>
    </div>
  </>;
}
