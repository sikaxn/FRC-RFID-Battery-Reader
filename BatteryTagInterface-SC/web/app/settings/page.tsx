"use client";

import { AlertTriangle, CheckCircle2, ClipboardList, Cpu, FileText, HardDrive, Radio, Save, Settings2, ShieldCheck, Usb, Zap } from "lucide-react";
import { useEffect, useState } from "react";
import { getJson, postJson } from "@/lib/api";
import type { ReaderStatus, Settings, SettingsResponse } from "@/lib/types";

const defaults: Settings = { readerSelection: "auto", verifyWrites: true, logging: "normal" };

export default function SettingsPage() {
  const [settings, setSettings] = useState<Settings>(defaults);
  const [saved, setSaved] = useState<Settings>(defaults);
  const [readers, setReaders] = useState<string[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<{ good: boolean; text: string } | null>(null);

  useEffect(() => {
    let active = true;
    void Promise.allSettled([getJson<SettingsResponse>("/api/settings"), getJson<ReaderStatus>("/api/status")]).then(([config, reader]) => {
      if (!active) return;
      if (config.status === "fulfilled") { setSettings(config.value.settings); setSaved(config.value.settings); setLoaded(true); }
      else setMessage({ good: false, text: config.reason instanceof Error ? config.reason.message : "Could not load settings" });
      if (reader.status === "fulfilled") setReaders(reader.value.readers);
    });
    return () => { active = false; };
  }, []);

  const dirty = JSON.stringify(settings) !== JSON.stringify(saved);
  async function save() {
    setSaving(true); setMessage(null);
    try {
      const result = await postJson<{ settings: Settings }>("/api/settings", settings);
      setSettings(result.settings); setSaved(result.settings);
      setMessage({ good: true, text: "Settings saved on SystemCore." });
    } catch (cause) { setMessage({ good: false, text: cause instanceof Error ? cause.message : "Could not save settings" }); }
    finally { setSaving(false); }
  }

  const readerChoices = Array.from(new Set([settings.readerSelection, ...readers])).filter(name => name !== "auto");

  return <>
    <div className="page-heading"><div><div className="eyebrow">CONFIGURATION</div><h1>Settings</h1><p>Configure the reader and write behavior.</p></div><button className="primary-button" type="button" onClick={() => void save()} disabled={!loaded || saving || !dirty}><Save size={16}/> {saving ? "Saving…" : "Save settings"}</button></div>
    {message && <div className={`notice ${message.good ? "success" : "danger"}`} role="status">{message.good ? <CheckCircle2 size={18}/> : <AlertTriangle size={18}/>}<div><span>{message.text}</span></div></div>}
    <div className="notice info"><Settings2 size={18}/><div><strong>Tag management is active</strong><span>Reader selection, write verification, and logging are available. Automatic tracking controls are shown below for the next service integration.</span></div></div>

    <div className="settings-grid">
      <section className="panel"><div className="panel-title"><Usb size={18}/><h2>Reader selection</h2><span className="active-chip">ACTIVE</span></div><p className="panel-description">Choose which PC/SC reader handles battery tags.</p><label className="field"><span>NFC reader</span><select value={settings.readerSelection} disabled={!loaded} onChange={e => setSettings({ ...settings, readerSelection: e.target.value })}><option value="auto">Automatic · first available reader</option>{readerChoices.map(name => <option key={name} value={name}>{name}</option>)}</select></label><p className="field-help">{readers.length ? `${readers.length} reader${readers.length === 1 ? "" : "s"} currently detected.` : "No readers currently detected. Automatic selection will wait for one."}</p></section>

      <section className="panel"><div className="panel-title"><ShieldCheck size={18}/><h2>Write verification</h2><span className="active-chip">ACTIVE</span></div><p className="panel-description">Read the tag back after each write and compare it with the requested record.</p><label className="switch-row"><div><strong>Verify after writing</strong><span>Recommended for pit use</span></div><input type="checkbox" checked={settings.verifyWrites} disabled={!loaded} onChange={e => setSettings({ ...settings, verifyWrites: e.target.checked })}/></label><div className="field future-field"><span>Retry limit</span><select disabled defaultValue="0"><option value="0">Not available in this service</option></select><small>Automatic retry is planned with the tracking engine.</small></div></section>

      <section className="panel"><div className="panel-title"><FileText size={18}/><h2>Logging</h2><span className="active-chip">ACTIVE</span></div><p className="panel-description">Debug logging includes API requests in the SystemCore journal.</p><label className="field"><span>Verbosity</span><select value={settings.logging} disabled={!loaded} onChange={e => setSettings({ ...settings, logging: e.target.value as Settings["logging"] })}><option value="normal">Normal</option><option value="debug">Debug</option></select></label></section>
    </div>

    <div className="section-heading settings-section-heading"><div><h2>Automatic tracking</h2><p>These controls will become available when the tracker and data sources are connected.</p></div><span className="planned-chip">PLANNED</span></div>
    <div className="settings-grid planned-grid">
      <section className="panel planned"><div className="panel-title"><Cpu size={18}/><h2>Operating mode</h2></div><p className="panel-description">Choose whether the service tracks robot usage or manages tags only.</p><label className="field"><span>Mode</span><select disabled defaultValue="management"><option value="management">Tag management only · current mode</option><option value="automatic">Automatic tracking</option></select></label></section>

      <section className="panel planned"><div className="panel-title"><ClipboardList size={18}/><h2>Write strategy</h2></div><p className="panel-description">Choose when to commit usage to a tag. Energy calculation can continue independently of these events.</p><div className="check-list"><label><input type="checkbox" disabled/> Initial detection</label><label><input type="checkbox" disabled/> First enable</label><label><input type="checkbox" disabled/> Disable transition</label><label><input type="checkbox" disabled/> Robot code stopped</label><label><input type="checkbox" disabled/> Periodic checkpoint</label></div></section>

      <section className="panel planned"><div className="panel-title"><HardDrive size={18}/><h2>Power distribution</h2></div><p className="panel-description">Detect a REV PDH or CTRE PDP, or select one manually.</p><div className="form-grid"><label className="field"><span>PD discovery</span><select disabled defaultValue="automatic"><option value="automatic">Automatic</option><option value="manual">Manual</option><option value="disabled">Disabled</option></select></label><label className="field"><span>CAN bus</span><input disabled placeholder="S0"/></label><label className="field"><span>Manufacturer</span><select disabled defaultValue="rev"><option value="rev">REV Robotics</option><option value="ctre">CTRE</option></select></label><label className="field"><span>Device ID</span><input disabled type="number" placeholder="1"/></label></div></section>

      <section className="panel planned"><div className="panel-title"><Zap size={18}/><h2>Measurement sources</h2></div><p className="panel-description">Voltage and energy data sources are configured separately.</p><div className="form-grid"><label className="field"><span>Voltage source</span><select disabled defaultValue="automatic"><option value="automatic">Automatic PD</option><option value="systemcore">SystemCore voltage</option><option value="java">Java driver</option></select></label><label className="field"><span>Energy data source</span><select disabled defaultValue="pd"><option value="pd">PD integration</option><option value="java">Java driver</option><option value="off">Disabled</option></select></label></div></section>

      <section className="panel planned"><div className="panel-title"><Radio size={18}/><h2>Java driver</h2></div><p className="panel-description">The Java driver is optional for tag management and future PD-based tracking.</p><div className="feature-state"><span className="signal-dot neutral"/> No driver connection is required in the current mode.</div></section>
    </div>
  </>;
}
