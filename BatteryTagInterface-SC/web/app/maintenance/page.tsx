"use client";

import { AlertTriangle, ArchiveRestore, CheckCircle2, ChevronRight, Download, FileJson2, Fingerprint, LockKeyhole, Plus, RefreshCw, Save, ScanLine, ShieldCheck, Trash2, Upload, Wrench } from "lucide-react";
import { useCallback, useEffect, useState, type ChangeEvent } from "react";
import { getJson, postJson } from "@/lib/api";
import type { BatteryRead, BatteryRecord, BatteryUsage, ReaderStatus, ServiceStatus, SystemcoreStatus } from "@/lib/types";
import { batteryStatusNames, formatBatteryTime } from "@/lib/types";

type Message = { tone: "good" | "bad" | "warn"; text: string };
type WriteResult = { uid: string; battery: BatteryRecord; verified: boolean };
const emptyRecord = (): BatteryRecord => ({ sn: "", fu: "0000000000", cc: 0, n: 0, u: [] });
const errorText = (cause: unknown) => cause instanceof Error ? cause.message : "Request failed";

export default function MaintenancePage() {
  const [reader, setReader] = useState<ReaderStatus | null>(null);
  const [system, setSystem] = useState<SystemcoreStatus | null>(null);
  const [service, setService] = useState<ServiceStatus | null>(null);
  const [read, setRead] = useState<BatteryRead | null>(null);
  const [form, setForm] = useState<BatteryRecord>(emptyRecord);
  const [initSerial, setInitSerial] = useState("");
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
      setForm(structuredClone(result.battery));
      if (showMessage) setMessage({ tone: "good", text: `Read battery ${result.battery.sn} from tag ${result.uid}.` });
      return result;
    } catch (cause) {
      setRead(null);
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
  useEffect(() => { if (reader?.uid) void readRecord(); else if (reader && !reader.cardPresent) { setRead(null); setForm(emptyRecord()); setExpected(null); } }, [reader?.uid, reader?.cardPresent, readRecord]);

  let lockedReason: string | null = null;
  if (!service || !reader || !system) lockedReason = "Waiting for the service and robot state";
  else if (system.robotEnabled.enabled === true) lockedReason = "Robot is enabled";
  else if (system.robotEnabled.enabled === null) lockedReason = "Robot enable state is unavailable";
  else if (service.writeInProgress || busy) lockedReason = "A write is in progress";
  else if (!reader.cardPresent) lockedReason = "Place a tag on the reader";
  const writeLocked = lockedReason !== null;

  async function write(path: string, payload: unknown, label: string) {
    if (writeLocked) return;
    setBusy(true); setMessage(null); setVerification(null);
    try {
      const result = await postJson<WriteResult>(path, payload);
      setExpected(result.battery);
      setMessage({ tone: "good", text: `${label} saved${result.verified ? " and verified" : ""} on tag ${result.uid}.` });
      await readRecord();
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
    <div className="page-heading"><div><div className="eyebrow">BATTERY MANAGEMENT</div><h1>Maintenance</h1><p>Initialize, edit, back up, and verify battery tags.</p></div><button className="ghost-button" type="button" onClick={() => void readRecord(true)} disabled={!reader?.cardPresent || reading}><RefreshCw size={16} className={reading ? "spin" : ""}/> Read tag</button></div>
    <div className={`notice ${lockedReason ? "warning" : "success"}`}><LockKeyhole size={18}/><div><strong>{lockedReason ? "Writing locked" : "Ready to write"}</strong><span>{lockedReason ?? `Robot disabled · Tag ${reader?.uid ?? ""} present. Writes are checked again by the service.`}</span></div></div>
    {message && <div className={`notice ${message.tone === "good" ? "success" : message.tone === "bad" ? "danger" : "warning"}`} role="status">{message.tone === "good" ? <CheckCircle2 size={18}/> : <AlertTriangle size={18}/>}<div><span>{message.text}</span></div></div>}

    <div className="maintenance-grid">
      <section className="panel"><div className="panel-title"><ScanLine size={18}/><h2>Tag initialization</h2></div><p className="panel-description">Format a MIFARE Classic 1K card and create a new battery record. This clears the card&apos;s current user data.</p><div className="form-grid"><label className="field"><span>Battery serial number</span><input value={initSerial} onChange={e => setInitSerial(e.target.value)} maxLength={64} placeholder="A0025"/></label><label className="field"><span>First-use date <em>optional</em></span><input type="datetime-local" value={initDate} onChange={e => setInitDate(e.target.value)}/></label></div><div className="form-foot"><span>Leave the date empty to use trusted SystemCore time.</span><button className="primary-button" type="button" disabled={writeLocked || !initSerial.trim()} onClick={() => void initialize()}><Plus size={16}/> Initialize tag</button></div></section>

      <section className="panel"><div className="panel-title"><Fingerprint size={18}/><h2>Battery information</h2><span className="panel-title-aside">{read ? `UID ${read.uid}` : "No record loaded"}</span></div><p className="panel-description">Edit the stored identity and usage history. Only the latest 14 usage entries fit the tag format.</p><div className="form-grid"><label className="field"><span>Serial number</span><input value={form.sn} onChange={e => setForm({ ...form, sn: e.target.value })} disabled={!read} maxLength={64}/></label><label className="field"><span>Charge cycles</span><input type="number" min="0" step="1" value={form.cc} onChange={e => setForm({ ...form, cc: Number(e.target.value) })} disabled={!read}/></label><label className="field"><span>First use <em>YYMMDDHHMM UTC</em></span><input value={form.fu} onChange={e => setForm({ ...form, fu: e.target.value })} disabled={!read} maxLength={10}/></label><label className="field"><span>Battery status</span><select value={form.n} onChange={e => setForm({ ...form, n: Number(e.target.value) })} disabled={!read}>{batteryStatusNames.map((name, index) => <option key={name} value={index}>{name}</option>)}</select></label></div><div className="history-heading"><strong>Usage history</strong><span>{form.u.length} of 14 entries</span></div><div className="history-list">{form.u.length ? form.u.map((entry, index) => <div className="history-row" key={`${entry.i}-${index}`}><span className="history-index">#{entry.i}</span><label><span>Time · UTC</span><input aria-label={`Usage ${entry.i} time`} value={entry.t} maxLength={10} onChange={e => updateUsage(index, "t", e.target.value)} disabled={!read}/></label><label><span>Source</span><select aria-label={`Usage ${entry.i} source`} value={entry.d} onChange={e => updateUsage(index, "d", e.target.value)} disabled={!read}><option value={1}>Robot</option><option value={2}>Charger</option><option value={0}>Other</option></select></label><label><span>Energy · kJ</span><input aria-label={`Usage ${entry.i} energy`} type="number" min="0" step="1" value={entry.e} onChange={e => updateUsage(index, "e", e.target.value)} disabled={!read}/></label><label><span>Min V</span><input aria-label={`Usage ${entry.i} voltage`} type="number" min="0" step="0.01" value={entry.v} onChange={e => updateUsage(index, "v", e.target.value)} disabled={!read}/></label><button className="icon-button danger-text" type="button" title={`Remove usage ${entry.i}`} disabled={!read} onClick={() => setForm({ ...form, u: form.u.filter((_, position) => position !== index) })}><Trash2 size={16}/></button></div>) : <p className="empty-inline">No usage entries on this tag.</p>}</div><div className="form-foot"><span>{read ? `Stored first use: ${formatBatteryTime(read.battery.fu)}` : "Read a formatted battery tag to edit it."}</span><button className="primary-button" type="button" disabled={writeLocked || !read || !form.sn.trim()} onClick={() => void write("/api/battery/write", { battery: form }, "Battery record")}><Save size={16}/> Save record</button></div></section>

      <section className="panel"><div className="panel-title"><Plus size={18}/><h2>Manual usage</h2></div><p className="panel-description">Append a robot or charging event. Charging also increments the cycle count.</p><div className="form-grid three"><label className="field"><span>Usage type</span><select value={usageDevice} onChange={e => setUsageDevice(e.target.value)}><option value="robot">Robot usage</option><option value="charger">Charging</option></select></label><label className="field"><span>Energy · kJ</span><input type="number" min="0" step="1" value={usageEnergy} onChange={e => setUsageEnergy(e.target.value)}/></label><label className="field"><span>Minimum voltage · V</span><input type="number" min="0" step="0.01" value={usageVoltage} onChange={e => setUsageVoltage(e.target.value)}/></label></div><div className="form-foot"><span>The current trusted SystemCore time is used for the entry.</span><button className="primary-button" type="button" disabled={writeLocked || !read} onClick={() => void recordUsage()}><Plus size={16}/> Record usage</button></div></section>

      <section className="panel"><div className="panel-title"><ArchiveRestore size={18}/><h2>Backup and restore</h2></div><p className="panel-description">Export the current battery record as JSON or restore a saved record to the tag on the reader.</p><div className="backup-actions"><button className="secondary-button" type="button" disabled={!read} onClick={exportBackup}><Download size={17}/> Export JSON</button><label className="secondary-button file-button"><Upload size={17}/> Choose backup<input type="file" accept=".json,application/json" onChange={e => void selectBackup(e)}/></label></div>{restoreRecord && <div className="restore-preview"><FileJson2 size={18}/><div><strong>{restoreRecord.sn}</strong><span>{restoreName} · {restoreRecord.u.length} usage entries</span></div><button className="primary-button" type="button" disabled={writeLocked} onClick={() => void restore()}>Restore</button></div>}</section>

      <section className="panel"><div className="panel-title"><ShieldCheck size={18}/><h2>Verification</h2></div><p className="panel-description">Read the tag back and validate its battery record. After a write, compare it to the last saved record.</p><div className="form-foot"><span className={verification ? "verified-text" : ""}>{verification ?? "No verification performed in this browser session."}</span><button className="secondary-button" type="button" disabled={!reader?.cardPresent || reading} onClick={() => void verify()}><ShieldCheck size={17}/> Read back &amp; validate</button></div></section>
    </div>

    <details className="panel advanced-panel"><summary><div className="panel-title"><Wrench size={18}/><h2>Advanced tag diagnostics</h2></div><span>Raw NDEF and user-area tools <ChevronRight size={16}/></span></summary><div className="advanced-content"><p className="panel-description">Inspect the card UID, complete user area, and NDEF message. Raw writes replace the NDEF message and may remove the battery record.</p><button className="secondary-button" type="button" disabled={!reader?.cardPresent} onClick={() => void inspectRaw()}><ScanLine size={16}/> Read raw data</button>{raw && <div className="raw-fields"><label className="field"><span>UID</span><input readOnly value={raw.uid}/></label><label className="field"><span>NDEF message · hex</span><textarea readOnly rows={4} value={raw.ndefHex}/></label><label className="field"><span>User area · hex</span><textarea readOnly rows={7} value={raw.userAreaHex}/></label></div>}<div className="raw-write"><label className="field"><span>Replace NDEF message · hex</span><textarea rows={4} value={rawHex} onChange={e => setRawHex(e.target.value)} placeholder="Complete NDEF message, without TLV wrapper"/></label><button className="danger-button" type="button" disabled={writeLocked || !rawHex.trim()} onClick={() => void writeRaw()}>Write raw NDEF</button></div></div></details>
  </>;
}
