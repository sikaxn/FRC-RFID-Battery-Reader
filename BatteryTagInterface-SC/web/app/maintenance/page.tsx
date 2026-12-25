"use client";

import Link from "next/link";
import { AlertTriangle, ArchiveRestore, CheckCircle2, ChevronRight, Download, FileJson2, Fingerprint, LockKeyhole, Plus, RefreshCw, Save, ScanLine, ShieldCheck, Trash2, Upload, Wrench } from "lucide-react";
import { useCallback, useEffect, useRef, useState, type ChangeEvent } from "react";
import { ApiRequestError, getJson, postJson } from "@/lib/api";
import { useTimeDisplay } from "@/lib/time-display";
import type { BatteryRead, BatteryRecord, BatteryUsage, ReaderStatus, ServiceStatus, SystemcoreStatus } from "@/lib/types";
import { formatBatteryTime } from "@/lib/types";

type Message = { tone: "good" | "bad" | "warn"; text: string };
type WriteResult = { uid: string; battery: BatteryRecord; verified: boolean; queued?: boolean };
const emptyRecord = (): BatteryRecord => ({ sn: "", fu: "0000000000", cc: 0, n: 0, u: [] });
const errorText = (cause: unknown) => cause instanceof Error ? cause.message : "Request failed";

export default function MaintenancePage() {
  const { mode } = useTimeDisplay();
  const [reader, setReader] = useState<ReaderStatus | null>(null);
  const [system, setSystem] = useState<SystemcoreStatus | null>(null);
  const [service, setService] = useState<ServiceStatus | null>(null);
  const [read, setRead] = useState<BatteryRead | null>(null);
  const [invalidTag, setInvalidTag] = useState(false);
  const [form, setForm] = useState<BatteryRecord>(emptyRecord);
  const [initTeam, setInitTeam] = useState("");
  const initTeamTouched = useRef(false);
  const [initId, setInitId] = useState("");
  const [initSerial, setInitSerial] = useState("");
  const [initSerialTouched, setInitSerialTouched] = useState(false);
  const [initDate, setInitDate] = useState("");
  const [usageDevice, setUsageDevice] = useState("robot");
  const [usageEnergy, setUsageEnergy] = useState("0");
  const [usageVoltage, setUsageVoltage] = useState("0");
  const [restoreRecord, setRestoreRecord] = useState<BatteryRecord | null>(null);
  const [restoreName, setRestoreName] = useState("");
  const [raw, setRaw] = useState<{ uid: string; ndefHex: string; userAreaHex: string; text: string | null } | null>(null);
  const [rawHex, setRawHex] = useState("");
  const [expected, setExpected] = useState<BatteryRecord | null>(null);
  const [verification, setVerification] = useState<string | null>(null);
  const [message, setMessage] = useState<Message | null>(null);
  const [busy, setBusy] = useState(false);
  const [reading, setReading] = useState(false);
  const sawQueuedWrite = useRef(false);

  const refreshSignals = useCallback(async () => {
    const [r, s, v] = await Promise.allSettled([
      getJson<ReaderStatus>("/api/status"),
      getJson<SystemcoreStatus>("/api/systemcore/status"),
      getJson<ServiceStatus>("/api/service/status"),
    ]);
    setReader(r.status === "fulfilled" ? r.value : null);
    setSystem(s.status === "fulfilled" ? s.value : null);
    setService(v.status === "fulfilled" ? v.value : null);
  }, []);

  const readRecord = useCallback(async (showMessage = false) => {
    setReading(true);
    try {
      const result = await getJson<BatteryRead>("/api/battery/read");
      setRead(result);
      setInvalidTag(false);
      setForm(structuredClone(result.battery));
      if (showMessage) setMessage({ tone: "good", text: `Read battery ${result.battery.sn} from tag ${result.uid}.` });
      return result;
    } catch (cause) {
      setRead(null);
      setInvalidTag(cause instanceof ApiRequestError && cause.code === "invalid_battery_tag");
      setForm(emptyRecord());
      if (showMessage) setMessage({ tone: "bad", text: errorText(cause) });
      return null;
    } finally { setReading(false); }
  }, []);

  useEffect(() => {
    void refreshSignals();
    const timer = window.setInterval(refreshSignals, 3000);
    return () => window.clearInterval(timer);
  }, [refreshSignals]);
  useEffect(() => {
    let active = true;
    void getJson<{ teamNumber: number | null }>("/api/systemcore/team").then(result => {
      if (active && !initTeamTouched.current && result.teamNumber !== null) setInitTeam(String(result.teamNumber));
    }).catch(() => {});
    return () => { active = false; };
  }, []);
  useEffect(() => { if (reader?.uid) void readRecord(); else if (reader && !reader.cardPresent) { setRead(null); setInvalidTag(false); setForm(emptyRecord()); setExpected(null); } }, [reader?.uid, reader?.cardPresent, readRecord]);
  useEffect(() => {
    if (service?.queuedWrite) sawQueuedWrite.current = true;
    else if (service && sawQueuedWrite.current) {
      sawQueuedWrite.current = false;
      setMessage(null);
      if (reader?.cardPresent) void readRecord();
    }
  }, [service?.queuedWrite, reader?.cardPresent, readRecord]);

  const suggestedSerial = /^\d{1,5}$/.test(initTeam) && /^\d{1,3}$/.test(initId) && Number(initId) <= 899
    ? `${String(Number(initTeam)).padEnd(5, "-")}${String(Number(initId)).padStart(3, "0")}` : "";
  useEffect(() => { if (!initSerialTouched) setInitSerial(suggestedSerial); }, [suggestedSerial, initSerialTouched]);

  const initEditLocked = !service || !system || system.robotEnabled.enabled !== false || service.writeInProgress || busy;
  const editLocked = initEditLocked || Boolean(service?.automaticPendingWrite || service?.tagSwapped);
  let lockedReason: string | null = null;
  if (!service || !reader || !system) lockedReason = "Waiting for the service and robot state";
  else if (system.robotEnabled.enabled === true) lockedReason = "Robot is enabled";
  else if (system.robotEnabled.enabled === null) lockedReason = "Robot enable state is unavailable";
  else if (service.tagSwapped) lockedReason = `Battery tag swapped since boot; expected UID ${service.expectedTagUid}`;
  else if (service.automaticPendingWrite) lockedReason = "Automatic usage write is pending";
  else if (service.writeInProgress || busy) lockedReason = "A write is in progress";
  else if (!reader.cardPresent) lockedReason = "Place a tag on the reader";
  const writeLocked = lockedReason !== null;
  const initWriteLocked = initEditLocked || !reader?.cardPresent;

  async function write(path: string, payload: unknown, label: string) {
    if (path === "/api/battery/init" ? initWriteLocked : writeLocked) return;
    setBusy(true); setMessage(null); setVerification(null);
    try {
      const result = await postJson<WriteResult>(path, payload);
      setExpected(result.queued ? null : result.battery);
      setMessage(result.queued ?
        { tone: "warn", text: `${label} queued for tag ${result.uid}. The latest record will be written when safe.` } :
        { tone: "good", text: `${label} saved${result.verified ? " and verified" : ""} on tag ${result.uid}.` });
      if (result.queued) {
        sawQueuedWrite.current = true;
        window.setTimeout(() => { void getJson<ServiceStatus>("/api/service/status").then(current => {
          if (!current.queuedWrite) { sawQueuedWrite.current = false; setMessage(null); void readRecord(); }
        }).catch(() => {}); }, 2500);
      }
      if (!result.queued) await readRecord();
      await refreshSignals();
    } catch (cause) { setMessage({ tone: "bad", text: errorText(cause) }); }
    finally { setBusy(false); }
  }

  function updateUsage(index: number, field: keyof BatteryUsage, value: string) {
    setForm(previous => ({ ...previous, u: previous.u.map((entry, position) => position === index ? { ...entry, [field]: field === "t" ? value : Number(value) } : entry) }));
  }

  async function initialize() {
    if (!initSerial.trim()) return setMessage({ tone: "bad", text: "Enter a battery serial number." });
    if (!window.confirm(`Initialize tag ${reader?.uid ?? ""}? This clears its current user data and writes battery ${initSerial.trim()}.`)) return;
    const fu = initDate ? (() => {
      const date = new Date(initDate);
      return Number.isNaN(date.valueOf()) ? "" : date.toISOString().slice(2, 4) + date.toISOString().slice(5, 7) + date.toISOString().slice(8, 10) + date.toISOString().slice(11, 13) + date.toISOString().slice(14, 16);
    })() : undefined;
    await write("/api/battery/init", { sn: initSerial.trim(), ...(fu ? { fu } : {}) }, "Battery tag");
  }

  async function recordUsage() {
    const extra = Number(usageEnergy), voltage = Number(usageVoltage);
    if (!Number.isInteger(extra) || extra < 0 || !Number.isFinite(voltage) || voltage < 0) return setMessage({ tone: "bad", text: "Enter nonnegative energy in whole kJ and a nonnegative voltage." });
    await write("/api/battery/usage", { device: usageDevice, extra, voltage }, usageDevice === "charger" ? "Charging record" : "Robot usage");
  }

  function exportBackup() {
    if (!read) return;
    const payload = { schema: "battery-tag-backup-v1", exportedAt: new Date().toISOString(), uid: read.uid, battery: read.battery };
    const url = URL.createObjectURL(new Blob([JSON.stringify(payload, null, 2) + "\n"], { type: "application/json" }));
    const link = document.createElement("a"); link.href = url; link.download = `battery-${read.battery.sn || read.uid}.json`; link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    setMessage({ tone: "good", text: `Exported battery ${read.battery.sn} as JSON.` });
  }

  async function selectBackup(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) return;
    try {
      const data = JSON.parse(await file.text());
      const candidate = data.battery ?? data;
      if (!candidate || typeof candidate !== "object" || typeof candidate.sn !== "string" || !Array.isArray(candidate.u)) throw new Error("File does not contain a battery record.");
      setRestoreRecord(candidate as BatteryRecord); setRestoreName(file.name);
      setMessage({ tone: "warn", text: `Ready to restore ${candidate.sn} from ${file.name}. Review the serial before writing.` });
    } catch (cause) { setRestoreRecord(null); setRestoreName(""); setMessage({ tone: "bad", text: errorText(cause) }); }
    event.target.value = "";
  }

  async function restore() {
    if (!restoreRecord || !window.confirm(`Replace the current tag record with battery ${restoreRecord.sn} from ${restoreName}?`)) return;
    await write("/api/battery/write", { battery: restoreRecord }, "Restored battery record");
    setRestoreRecord(null); setRestoreName("");
  }

  async function verify() {
    setReading(true); setVerification(null);
    try {
      const result = await getJson<BatteryRead>("/api/battery/read");
      if (expected && JSON.stringify(result.battery) !== JSON.stringify(expected)) throw new Error("Read-back differs from the last written record.");
      setVerification(`Record valid on tag ${result.uid}${expected ? " and matches the last write" : ""}.`);
      setRead(result); setForm(structuredClone(result.battery));
      setMessage({ tone: "good", text: "Tag read-back passed." });
    } catch (cause) { setVerification(null); setMessage({ tone: "bad", text: errorText(cause) }); }
    finally { setReading(false); }
  }

  async function inspectRaw() {
    try { setRaw(await getJson("/api/read")); setMessage(null); }
    catch (cause) { setMessage({ tone: "bad", text: errorText(cause) }); }
  }

  async function writeRaw() {
    if (!window.confirm("Replace the tag's NDEF message with the supplied raw bytes?")) return;
    setBusy(true);
    try {
      const result = await postJson<{ uid: string; verified: boolean }>("/api/write-raw", { hex: rawHex });
      setMessage({ tone: "good", text: `Raw NDEF written to ${result.uid}${result.verified ? " and verified" : ""}.` });
      setRaw(null); setRead(null); await readRecord();
    } catch (cause) { setMessage({ tone: "bad", text: errorText(cause) }); }
    finally { setBusy(false); }
  }

  return <>
    <div className="page-heading"><div><div className="eyebrow">ADVANCED TAG TOOLS</div><h1>Tag Maintenance</h1><p>Initialize, edit, back up, and verify battery tags.</p></div><button className="ghost-button" type="button" onClick={() => void readRecord(true)} disabled={!reader?.cardPresent || reading}><RefreshCw size={16} className={reading ? "spin" : ""}/> Read tag</button></div>
    <div className={`notice ${lockedReason ? "warning" : "success"}`}><LockKeyhole size={18}/><div><strong>{lockedReason ? "Writing locked" : "Ready to write"}</strong><span>{lockedReason ?? `Robot disabled · Tag ${reader?.uid ?? ""} present. Writes are checked again by the service.`}</span></div></div>
    {service?.tagSwapped && <div className="notice danger" role="alert"><AlertTriangle size={18}/><div><strong>Battery tag swapped since boot</strong><span>Expected UID {service.expectedTagUid}; found {service.currentTagUid}. Existing battery record writes are blocked. You can <Link href="/battery-tag/">override the active tag</Link> or initialize a compatible blank tag below.</span></div></div>}
    {invalidTag && reader?.cardPresent && <div className="notice warning" role="status"><AlertTriangle size={18}/><div><strong>Tag has no readable battery record</strong><span>Inspect the raw data below. If this is a compatible MIFARE Classic 1K tag you want to use for a battery, initialize it here.</span></div></div>}
    {message && <div className={`notice ${message.tone === "good" ? "success" : message.tone === "bad" ? "danger" : "warning"}`} role="status">{message.tone === "good" ? <CheckCircle2 size={18}/> : <AlertTriangle size={18}/>}<div><span>{message.text}</span></div></div>}

    <div className="maintenance-grid">
      <section className="panel"><div className="panel-title"><ScanLine size={18}/><h2>Tag initialization</h2></div><p className="panel-description">Format a MIFARE Classic 1K card and create a new battery record. This clears the card&apos;s current user data.</p><div className="form-grid"><label className="field"><span>Team number <em>from SystemCore, editable</em></span><input inputMode="numeric" pattern="[0-9]*" maxLength={5} value={initTeam} disabled={initEditLocked} onChange={e => { initTeamTouched.current = true; setInitTeam(e.target.value.replace(/\D/g, "").slice(0, 5)); }} placeholder="Team number"/></label><label className="field"><span>Battery ID <em>0–899</em></span><input inputMode="numeric" pattern="[0-9]*" maxLength={3} value={initId} disabled={initEditLocked} onChange={e => setInitId(e.target.value.replace(/\D/g, "").slice(0, 3))} placeholder="025"/></label><label className="field"><span>Battery serial number <em>editable</em></span><input value={initSerial} disabled={initEditLocked} onChange={e => { setInitSerialTouched(true); setInitSerial(e.target.value); }} maxLength={64} placeholder="5516-025"/></label><label className="field"><span>First-use date <em>optional</em></span><input type="datetime-local" value={initDate} disabled={initEditLocked} onChange={e => setInitDate(e.target.value)}/></label></div><div className="suggested-row"><span>{suggestedSerial ? `Suggested serial: ${suggestedSerial}` : "Enter a battery ID for a team-based serial, or type any serial."}</span><button className="text-button" type="button" disabled={initEditLocked || !suggestedSerial} onClick={() => { setInitSerialTouched(false); setInitSerial(suggestedSerial); }}>Use suggested</button></div><div className="form-foot"><span>Only the serial is stored on the tag. Leave the date empty to use trusted SystemCore time.</span><button className="primary-button" type="button" disabled={initWriteLocked || !initSerial.trim()} onClick={() => void initialize()}><Plus size={16}/> Initialize tag</button></div></section>

      <section className="panel"><div className="panel-title"><Fingerprint size={18}/><h2>Battery information</h2><span className="panel-title-aside">{read ? `UID ${read.uid}` : "No record loaded"}</span></div><p className="panel-description">Edit the stored identity and usage history. Only the latest 14 usage entries fit the tag format. Set everyday status on the Battery Tag page.</p><div className="form-grid"><label className="field"><span>Serial number</span><input value={form.sn} onChange={e => setForm({ ...form, sn: e.target.value })} disabled={!read || editLocked} maxLength={64}/></label><label className="field"><span>Charge cycles</span><input type="number" min="0" step="1" value={form.cc} onChange={e => setForm({ ...form, cc: Number(e.target.value) })} disabled={!read || editLocked}/></label><label className="field"><span>First use <em>YYMMDDHHMM UTC</em></span><input value={form.fu} onChange={e => setForm({ ...form, fu: e.target.value })} disabled={!read || editLocked} maxLength={10}/></label></div><div className="history-heading"><strong>Usage history</strong><span>{form.u.length} of 14 entries</span></div><div className="history-list">{form.u.length ? form.u.map((entry, index) => <div className="history-row" key={`${entry.i}-${index}`}><span className="history-index">#{entry.i}</span><label><span>Time · UTC</span><input aria-label={`Usage ${entry.i} time`} value={entry.t} maxLength={10} onChange={e => updateUsage(index, "t", e.target.value)} disabled={!read || editLocked}/></label><label><span>Source</span><select aria-label={`Usage ${entry.i} source`} value={entry.d} onChange={e => updateUsage(index, "d", e.target.value)} disabled={!read || editLocked}><option value={1}>Robot</option><option value={2}>Charger</option><option value={0}>Other</option></select></label><label><span>Energy · kJ</span><input aria-label={`Usage ${entry.i} energy`} type="number" min="0" step="1" value={entry.e} onChange={e => updateUsage(index, "e", e.target.value)} disabled={!read || editLocked}/></label><label><span>Min V</span><input aria-label={`Usage ${entry.i} voltage`} type="number" min="0" step="0.01" value={entry.v} onChange={e => updateUsage(index, "v", e.target.value)} disabled={!read || editLocked}/></label><button className="icon-button danger-text" type="button" title={`Remove usage ${entry.i}`} disabled={!read || editLocked} onClick={() => setForm({ ...form, u: form.u.filter((_, position) => position !== index) })}><Trash2 size={16}/></button></div>) : <p className="empty-inline">No usage entries on this tag.</p>}</div><div className="form-foot"><span>{read ? `Stored first use: ${formatBatteryTime(read.battery.fu, mode)}` : "Read a formatted battery tag to edit it."}</span><button className="primary-button" type="button" disabled={writeLocked || !read || !form.sn.trim()} onClick={() => void write("/api/battery/write", { battery: form }, "Battery record")}><Save size={16}/> Save record</button></div></section>

      <section className="panel"><div className="panel-title"><Plus size={18}/><h2>Manual usage</h2></div><p className="panel-description">Append a robot or charging event. Charging also increments the cycle count.</p><div className="form-grid three"><label className="field"><span>Usage type</span><select value={usageDevice} disabled={editLocked} onChange={e => setUsageDevice(e.target.value)}><option value="robot">Robot usage</option><option value="charger">Charging</option></select></label><label className="field"><span>Energy · kJ</span><input type="number" min="0" step="1" value={usageEnergy} disabled={editLocked} onChange={e => setUsageEnergy(e.target.value)}/></label><label className="field"><span>Minimum voltage · V</span><input type="number" min="0" step="0.01" value={usageVoltage} disabled={editLocked} onChange={e => setUsageVoltage(e.target.value)}/></label></div><div className="form-foot"><span>The current trusted SystemCore time is used for the entry.</span><button className="primary-button" type="button" disabled={writeLocked || !read} onClick={() => void recordUsage()}><Plus size={16}/> Record usage</button></div></section>

      <section className="panel"><div className="panel-title"><ArchiveRestore size={18}/><h2>Backup and restore</h2></div><p className="panel-description">Export the current battery record as JSON or restore a saved record to the tag on the reader.</p><div className="backup-actions"><button className="secondary-button" type="button" disabled={!read} onClick={exportBackup}><Download size={17}/> Export JSON</button><label className="secondary-button file-button"><Upload size={17}/> Choose backup<input type="file" accept=".json,application/json" onChange={e => void selectBackup(e)}/></label></div>{restoreRecord && <div className="restore-preview"><FileJson2 size={18}/><div><strong>{restoreRecord.sn}</strong><span>{restoreName} · {restoreRecord.u.length} usage entries</span></div><button className="primary-button" type="button" disabled={writeLocked} onClick={() => void restore()}>Restore</button></div>}</section>

      <section className="panel"><div className="panel-title"><ShieldCheck size={18}/><h2>Verification</h2></div><p className="panel-description">Read the tag back and validate its battery record. After a write, compare it to the last saved record.</p><div className="form-foot"><span className={verification ? "verified-text" : ""}>{verification ?? "No verification performed in this browser session."}</span><button className="secondary-button" type="button" disabled={!reader?.cardPresent || reading || service?.queuedWrite} onClick={() => void verify()}><ShieldCheck size={17}/> Read back &amp; validate</button></div></section>
    </div>

    <details className="panel advanced-panel"><summary><div className="panel-title"><Wrench size={18}/><h2>Advanced tag diagnostics</h2></div><span>Raw NDEF and user-area tools <ChevronRight size={16}/></span></summary><div className="advanced-content"><p className="panel-description">Inspect the card UID, complete user area, and NDEF message. Raw writes replace the NDEF message and may remove the battery record.</p><button className="secondary-button" type="button" disabled={!reader?.cardPresent} onClick={() => void inspectRaw()}><ScanLine size={16}/> Read raw data</button>{raw && <div className="raw-fields"><label className="field"><span>UID</span><input readOnly value={raw.uid}/></label><label className="field"><span>NDEF message · hex</span><textarea readOnly rows={4} value={raw.ndefHex}/></label><label className="field"><span>User area · hex</span><textarea readOnly rows={7} value={raw.userAreaHex}/></label></div>}<div className="raw-write"><label className="field"><span>Replace NDEF message · hex</span><textarea rows={4} value={rawHex} disabled={editLocked} onChange={e => setRawHex(e.target.value)} placeholder="Complete NDEF message, without TLV wrapper"/></label><button className="danger-button" type="button" disabled={writeLocked || !rawHex.trim()} onClick={() => void writeRaw()}>Write raw NDEF</button></div></div></details>
  </>;
}
