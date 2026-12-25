"use client";

import Link from "next/link";
import { AlertTriangle, ArrowUpRight, BatteryCharging, CheckCircle2, Clock3, Hash, History, RefreshCw, Save, ScanLine, ShieldCheck, Tag } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { ApiRequestError, getJson, postJson } from "@/lib/api";
import { useTimeDisplay } from "@/lib/time-display";
import type { BatteryRead, BatteryRecord, LastBattery, ReaderStatus, ServiceStatus, SystemcoreStatus } from "@/lib/types";
import { batteryStatusNames, formatBatteryTime } from "@/lib/types";

const descriptions = ["Ready for normal competition use", "Reserved for practice", "Do not use this battery", "Team-defined status"];
const errorText = (cause: unknown) => cause instanceof Error ? cause.message : "Request failed";

export default function BatteryTagPage() {
  const { mode } = useTimeDisplay();
  const [reader, setReader] = useState<ReaderStatus | null>(null);
  const [system, setSystem] = useState<SystemcoreStatus | null>(null);
  const [service, setService] = useState<ServiceStatus | null>(null);
  const [record, setRecord] = useState<BatteryRead | null>(null);
  const [lastRecord, setLastRecord] = useState<LastBattery | null>(null);
  const [selected, setSelected] = useState(0);
  const [readError, setReadError] = useState<string | null>(null);
  const [invalidTag, setInvalidTag] = useState(false);
  const [message, setMessage] = useState<{ good: boolean; text: string; queued?: boolean } | null>(null);
  const sawQueuedWrite = useRef(false);
  const [reading, setReading] = useState(false);
  const [saving, setSaving] = useState(false);

  const refreshSignals = useCallback(async () => {
    const [r, s, v, last] = await Promise.allSettled([
      getJson<ReaderStatus>("/api/status"),
      getJson<SystemcoreStatus>("/api/systemcore/status"),
      getJson<ServiceStatus>("/api/service/status"),
      getJson<LastBattery>("/api/battery/last"),
    ]);
    setReader(r.status === "fulfilled" ? r.value : null);
    setSystem(s.status === "fulfilled" ? s.value : null);
    setService(v.status === "fulfilled" ? v.value : null);
    setLastRecord(last.status === "fulfilled" && last.value.battery ? last.value : null);
  }, []);

  const readTag = useCallback(async (announce = false) => {
    setReading(true); setReadError(null);
    try {
      const result = await getJson<BatteryRead>("/api/battery/read");
      setRecord(result); setSelected(result.battery.n);
      setLastRecord({ uid: result.uid, battery: result.battery });
      setInvalidTag(false);
      if (announce) setMessage({ good: true, text: `Read battery ${result.battery.sn} from tag ${result.uid}.` });
    } catch (cause) {
      setRecord(null); setReadError(errorText(cause));
      setInvalidTag(cause instanceof ApiRequestError && cause.code === "invalid_battery_tag");
      if (announce) setMessage({ good: false, text: errorText(cause) });
    } finally { setReading(false); }
  }, []);

  useEffect(() => { void refreshSignals(); const timer = window.setInterval(refreshSignals, 3000); return () => window.clearInterval(timer); }, [refreshSignals]);
  useEffect(() => { if (reader?.uid) void readTag(); else if (reader && !reader.cardPresent) { setRecord(null); setReadError(null); setInvalidTag(false); setMessage(null); } }, [reader?.uid, reader?.cardPresent, readTag]);
  useEffect(() => { if (reader?.cardPresent === false && lastRecord?.battery) setSelected(lastRecord.battery.n); }, [reader?.cardPresent, lastRecord?.uid, lastRecord?.battery?.n]);
  useEffect(() => {
    if (service?.queuedWrite) sawQueuedWrite.current = true;
    else if (service && sawQueuedWrite.current) {
      sawQueuedWrite.current = false;
      setMessage(null);
      if (reader?.cardPresent) void readTag();
    }
  }, [service?.queuedWrite, reader?.cardPresent, readTag]);

  let lockedReason: string | null = null;
  if (!reader || !system || !service) lockedReason = "Waiting for service and robot state";
  else if (system.robotEnabled.enabled === true) lockedReason = "Robot is enabled";
  else if (system.robotEnabled.enabled === null) lockedReason = "Robot enable state is unavailable";
  else if (service.tagSwapped) lockedReason = `Battery tag swapped since boot; expected UID ${service.expectedTagUid}`;
  else if (service.automaticPendingWrite) lockedReason = "Automatic usage write is pending";
  else if (service.writeInProgress || saving) lockedReason = "A write is in progress";
  else if (!reader.cardPresent) lockedReason = "Place a tag on the reader";
  else if (!record || record.uid !== reader.uid) lockedReason = "Read a battery tag first";

  async function saveStatus() {
    if (lockedReason || !record || record.uid !== reader?.uid || selected === record.battery.n) return;
    setSaving(true); setMessage(null);
    try {
      const result = await postJson<{ uid: string; battery: BatteryRecord; verified: boolean; queued?: boolean }>("/api/battery/status", { n: selected });
      setMessage({ good: true, queued: result.queued, text: result.queued ?
        `${batteryStatusNames[result.battery.n]} status queued for tag ${result.uid}. It has not been written yet.` :
        `Status set to ${batteryStatusNames[result.battery.n]}${result.verified ? " and verified" : ""} on tag ${result.uid}.` });
      if (result.queued) {
        sawQueuedWrite.current = true;
        window.setTimeout(() => { void getJson<ServiceStatus>("/api/service/status").then(current => {
          if (!current.queuedWrite) { sawQueuedWrite.current = false; setMessage(null); void readTag(); }
        }).catch(() => {}); }, 2500);
      }
      if (!result.queued) await readTag();
      await refreshSignals();
    } catch (cause) { setMessage({ good: false, text: errorText(cause) }); }
    finally { setSaving(false); }
  }

  async function acceptTagOverride() {
    if (!reader?.uid || !service?.tagSwapped || record?.uid !== reader.uid) return;
    if (!window.confirm(`Use tag ${reader.uid} instead of ${service.expectedTagUid} for this boot? Any pending session for the previous tag will stop tracking.`)) return;
    setSaving(true); setMessage(null);
    try {
      await postJson("/api/tag/override", { uid: reader.uid });
      setMessage({ good: true, text: `Tag ${reader.uid} is now the active battery tag.` });
      await refreshSignals();
    } catch (cause) { setMessage({ good: false, text: errorText(cause) }); }
    finally { setSaving(false); }
  }

  const visibleRecord = reader?.cardPresent ? (record?.uid === reader.uid ? record : null) : lastRecord;
  const showingCached = reader?.cardPresent === false && Boolean(lastRecord?.battery);
  const battery = visibleRecord?.battery;
  return <>
    <div className="page-heading"><div><div className="eyebrow">TAG WORKSPACE</div><h1>Battery Tag</h1><p>Read a battery and set its day-to-day status.</p></div><button className="ghost-button" type="button" onClick={() => void readTag(true)} disabled={!reader?.cardPresent || reading}><RefreshCw size={16} className={reading ? "spin" : ""}/> Read tag</button></div>
    {message && <div className={`notice ${message.queued ? "warning" : message.good ? "success" : "danger"}`} role="status">{message.good && !message.queued ? <CheckCircle2 size={18}/> : <AlertTriangle size={18}/>}<div><span>{message.text}</span></div></div>}
    {readError && <div className="notice warning"><AlertTriangle size={18}/><div><strong>{invalidTag ? "Not an initialized battery tag" : "Battery record unavailable"}</strong><span>{readError}{invalidTag ? "." : ". Check the reader and try again."}</span></div></div>}
    {service?.tagSwapped && reader?.cardPresent && <div className="notice danger tag-swap-notice" role="alert"><AlertTriangle size={18}/><div><strong>Battery tag swapped since boot</strong><span>Expected UID {service.expectedTagUid}; found {reader.uid}. Writes are blocked until you explicitly use this tag. Initialization is available in Tag Maintenance.</span>{record && <button className="secondary-button" type="button" disabled={saving || system?.robotEnabled.enabled !== false} onClick={() => void acceptTagOverride()}>Use this tag</button>}</div></div>}
    <div className="tag-layout">
      <div className="tag-column">
        <section className="panel tag-summary"><div className="panel-title"><Tag size={18}/><h2>{showingCached ? "Last known battery" : "Tag on reader"}</h2><span className={`status-pill ${showingCached ? "neutral" : battery ? (battery.n === 0 ? "good" : battery.n === 2 ? "bad" : "warn") : "neutral"}`}>{showingCached ? "Tag removed" : battery ? batteryStatusNames[battery.n] : reader?.cardPresent ? invalidTag ? "Not a battery tag" : "Present" : "No tag"}</span></div><div className="tag-identity"><div><span>BATTERY SERIAL NUMBER</span><strong>{battery?.sn || "—"}</strong><small>{reader?.uid ? `UID ${reader.uid}` : showingCached ? `Last known UID ${lastRecord?.uid} · Read-only until the tag returns` : "Place a tag on the NFC reader"}</small></div><BatteryCharging size={62} strokeWidth={1.2}/></div><div className="tag-facts"><div><Hash size={17}/><span>Charge cycles</span><strong>{battery?.cc ?? "—"}</strong></div><div><Clock3 size={17}/><span>First use</span><strong>{battery ? formatBatteryTime(battery.fu, mode) : "—"}</strong></div><div><History size={17}/><span>Usage entries</span><strong>{battery?.u.length ?? "—"}</strong></div></div></section>
        <section className="panel tag-history"><div className="panel-title"><History size={18}/><h2>Recent usage</h2></div>{battery?.u.length ? <div className="usage-table"><div className="usage-table-head"><span>Entry</span><span>Time · {mode === "utc" ? "UTC" : "Local"}</span><span>Type</span><span>Energy</span><span>Min V</span></div>{[...battery.u].reverse().map(item => <div className="usage-table-row" key={item.i}><strong>#{item.i}</strong><span>{formatBatteryTime(item.t, mode)}</span><span>{item.d === 1 ? "Robot" : item.d === 2 ? "Charger" : "Other"}</span><span>{item.e} kJ</span><span>{Number(item.v) > 0 ? `${Number(item.v).toFixed(2)} V` : "—"}</span></div>)}</div> : <p className="empty-inline">{showingCached ? "No usage records in the last known battery data." : "No usage records on the current tag."}</p>}</section>
      </div>
      <div className="tag-column">
        <section className="panel tag-status"><div className="panel-title"><ShieldCheck size={18}/><h2>Battery status</h2></div><p className="panel-description">Choose the status that should be written to this tag.</p><div className="status-options">{batteryStatusNames.map((name, index) => <label key={name} className={`status-option ${selected === index ? "chosen" : ""}`}><input type="radio" name="battery-status" value={index} checked={selected === index} disabled={Boolean(lockedReason)} onChange={() => setSelected(index)}/><span className={`option-dot option-${index}`}/><span><strong>{name}</strong><small>{descriptions[index]}</small></span></label>)}</div><div className="form-foot"><span>{lockedReason ?? (selected === battery?.n ? "Choose a different status to save." : `Ready to write ${batteryStatusNames[selected]}.`)}</span><button className="primary-button" type="button" disabled={Boolean(lockedReason) || selected === battery?.n} onClick={() => void saveStatus()}><Save size={16}/> Save status</button></div></section>
        <section className="panel tag-help"><div className="panel-title"><ScanLine size={18}/><h2>Need more controls?</h2></div><p className="panel-description">Initialization, manual usage, record editing, backups, and raw diagnostics are in Tag Maintenance.</p><Link href="/maintenance/" className="secondary-button">Open Tag Maintenance <ArrowUpRight size={16}/></Link></section>
      </div>
    </div>
  </>;
}
