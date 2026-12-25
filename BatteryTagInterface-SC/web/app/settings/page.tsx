"use client";

import { AlertTriangle, CheckCircle2, ClipboardList, Cpu, FileText, Lightbulb, Radio, Save, ShieldCheck, Usb, Volume2, Zap } from "lucide-react";
import { useEffect, useState } from "react";
import { getJson, postJson } from "@/lib/api";
import type { ReaderStatus, Settings, SettingsResponse } from "@/lib/types";

const defaults: Settings = {
  readerSelection: "auto", verifyWrites: true, logging: "normal",
  operatingMode: "management", writeOnDisable: true, writeOnBoot: true,
  enforceDriverVersion: true,
};

export default function SettingsPage() {
  const [settings, setSettings] = useState<Settings>(defaults);
  const [saved, setSaved] = useState<Settings>(defaults);
  const [readers, setReaders] = useState<string[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [saving, setSaving] = useState(false);
  const [feedbackBusy, setFeedbackBusy] = useState(false);
  const [message, setMessage] = useState<{ good: boolean; text: string } | null>(null);

  useEffect(() => {
    let active = true;
    void Promise.allSettled([getJson<SettingsResponse>("/api/settings"), getJson<ReaderStatus>("/api/status")]).then(([config, reader]) => {
      if (!active) return;
      if (config.status === "fulfilled") {
        setSettings(config.value.settings);
        setSaved(config.value.settings);
        setLoaded(true);
      } else {
        setMessage({ good: false, text: config.reason instanceof Error ? config.reason.message : "Could not load settings" });
      }
      if (reader.status === "fulfilled") setReaders(reader.value.readers);
    });
    return () => { active = false; };
  }, []);

  const dirty = JSON.stringify(settings) !== JSON.stringify(saved);
  async function save() {
    setSaving(true);
    setMessage(null);
    try {
      const result = await postJson<{ settings: Settings }>("/api/settings", settings);
      setSettings(result.settings);
      setSaved(result.settings);
      setMessage({ good: true, text: "Settings saved on SystemCore." });
    } catch (cause) {
      setMessage({ good: false, text: cause instanceof Error ? cause.message : "Could not save settings" });
    } finally {
      setSaving(false);
    }
  }

  async function testReader(action: "beep" | "led" | "flash", color?: "off" | "red" | "green" | "amber") {
    setFeedbackBusy(true);
    setMessage(null);
    try {
      const result = await postJson<{ transport: "escape" | "card" }>("/api/reader/feedback", { action, ...(color ? { color } : {}) });
      const path = result.transport === "escape" ? "No-tag reader control" : "Tag connection";
      setMessage({ good: true, text: `${action === "beep" ? "Reader beep sent" : action === "flash" ? `${color} attention flash sent` : `Reader LED set to ${color}`} · ${path}.` });
    } catch (cause) {
      setMessage({ good: false, text: cause instanceof Error ? cause.message : "Reader test failed" });
    } finally {
      setFeedbackBusy(false);
    }
  }

  const readerChoices = Array.from(new Set([settings.readerSelection, ...readers])).filter(name => name !== "auto");

  return <>
    <div className="page-heading"><div><div className="eyebrow">CONFIGURATION</div><h1>Settings</h1><p>Choose how Battery Tracker records robot usage and writes tags.</p></div><button className="primary-button" type="button" onClick={() => void save()} disabled={!loaded || saving || !dirty}><Save size={16}/> {saving ? "Saving…" : "Save settings"}</button></div>
    {message && <div className={`notice ${message.good ? "success" : "danger"}`} role="status">{message.good ? <CheckCircle2 size={18}/> : <AlertTriangle size={18}/>}<div><span>{message.text}</span></div></div>}

    <div className="settings-grid">
      <section className="panel"><div className="panel-title"><Cpu size={18}/><h2>Operating mode</h2><span className="active-chip">ACTIVE</span></div><p className="panel-description">The service owns battery sessions. A robot driver is optional and supplies measurements.</p><label className="field"><span>Mode</span><select value={settings.operatingMode} disabled={!loaded} onChange={e => setSettings({ ...settings, operatingMode: e.target.value as Settings["operatingMode"] })}><option value="management">Tag management only</option><option value="automatic">Automatic tracking</option></select></label>{settings.operatingMode === "automatic" && <label className="switch-row boot-write-switch"><div><strong>New usage entry each boot</strong><span>Write a zeroed robot entry when the tag is detected; update that same entry after disable. A power cut leaves the initial entry on the tag.</span></div><input type="checkbox" checked={settings.writeOnBoot} disabled={!loaded} onChange={e => setSettings({ ...settings, writeOnBoot: e.target.checked })}/></label>}</section>

      <section className="panel"><div className="panel-title"><ClipboardList size={18}/><h2>Write strategy</h2><span className="active-chip">ACTIVE</span></div><p className="panel-description">Usage energy can accumulate continuously; the tag write happens after disable.</p><label className="switch-row"><div><strong>Write on disable</strong><span>Only when the robot is confirmed disabled</span></div><input type="checkbox" checked={settings.writeOnDisable} disabled={!loaded} onChange={e => setSettings({ ...settings, writeOnDisable: e.target.checked })}/></label><p className="field-help">A free write slot is used immediately. After a physical write, the next one must wait 10 seconds; newer edits stay queued.</p></section>

      <section className="panel"><div className="panel-title"><Usb size={18}/><h2>Reader selection</h2><span className="active-chip">ACTIVE</span></div><p className="panel-description">Choose which PC/SC reader handles battery tags.</p><label className="field"><span>NFC reader</span><select value={settings.readerSelection} disabled={!loaded} onChange={e => setSettings({ ...settings, readerSelection: e.target.value })}><option value="auto">Automatic · first available reader</option>{readerChoices.map(name => <option key={name} value={name}>{name}</option>)}</select></label><p className="field-help">{readers.length ? `${readers.length} reader${readers.length === 1 ? "" : "s"} detected.` : "No reader detected. Automatic selection will wait for one."}</p><div className="reader-tests"><strong>ACR122U test controls</strong><div className="reader-test-actions"><button className="secondary-button" type="button" disabled={!loaded || feedbackBusy || !readers.length || settings.readerSelection !== saved.readerSelection} onClick={() => void testReader("beep")}><Volume2 size={15}/> Test beep</button><span><Lightbulb size={15}/> Solid</span>{(["green", "red", "amber", "off"] as const).map(color => <button key={color} className="secondary-button" type="button" disabled={!loaded || feedbackBusy || !readers.length || settings.readerSelection !== saved.readerSelection} onClick={() => void testReader("led", color)}>{color}</button>)}</div><div className="reader-test-actions reader-flash-tests"><span><Lightbulb size={15}/> Attention flash</span>{(["amber", "red"] as const).map(color => <button key={color} className="secondary-button" type="button" disabled={!loaded || feedbackBusy || !readers.length || settings.readerSelection !== saved.readerSelection} onClick={() => void testReader("flash", color)}>{color}</button>)}</div><p className="field-help">No-tag control is used when supported. The normal status light resumes after a test. Save a changed reader selection before testing it.</p></div></section>

      <section className="panel"><div className="panel-title"><ShieldCheck size={18}/><h2>Write verification</h2><span className="active-chip">ACTIVE</span></div><p className="panel-description">Read the tag back after writing and compare the complete record.</p><label className="switch-row"><div><strong>Verify after writing</strong><span>Recommended for pit use</span></div><input type="checkbox" checked={settings.verifyWrites} disabled={!loaded} onChange={e => setSettings({ ...settings, verifyWrites: e.target.checked })}/></label></section>

      <section className="panel"><div className="panel-title"><Zap size={18}/><h2>Measurement sources</h2></div><p className="panel-description">The optional robot program can send voltage, power, or cumulative energy over NetworkTables. Without energy measurements, the service still tracks usage sessions.</p><div className="feature-state"><span className="signal-dot neutral"/> Energy data source: robot program when supplied</div></section>

      <section className="panel"><div className="panel-title"><Radio size={18}/><h2>Robot connection</h2><span className="active-chip">ACTIVE</span></div><p className="panel-description">The example joins SystemCore&apos;s NetworkTables server on port 6810. The service owns tag writes.</p><label className="switch-row"><div><strong>Require matching driver version</strong><span>Recommended for the bundled Java example. Turn off for a custom NT client that does not use the Battery Tracker version.</span></div><input type="checkbox" checked={settings.enforceDriverVersion} disabled={!loaded} onChange={e => setSettings({ ...settings, enforceDriverVersion: e.target.checked })}/></label></section>

      <section className="panel"><div className="panel-title"><FileText size={18}/><h2>Logging</h2><span className="active-chip">ACTIVE</span></div><p className="panel-description">Debug logging includes API requests in the SystemCore journal.</p><label className="field"><span>Verbosity</span><select value={settings.logging} disabled={!loaded} onChange={e => setSettings({ ...settings, logging: e.target.value as Settings["logging"] })}><option value="normal">Normal</option><option value="debug">Debug</option></select></label></section>
    </div>

    <div className="section-heading settings-section-heading"><div><h2>Additional triggers</h2><p>Initial detection, first enable, code stop, and periodic checkpoints are planned.</p></div><span className="planned-chip">PLANNED</span></div>
  </>;
}
