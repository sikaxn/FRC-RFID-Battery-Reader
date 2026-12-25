import Link from "next/link";
import { ArrowUpRight, BookOpen, Download, Radio, Smartphone } from "lucide-react";

const apps = [
  {
    platform: "Android",
    store: "Google Play",
    description: "Read and manage battery tags with an NFC capable Android phone.",
    url: "https://play.google.com/store/apps/details?id=com.IronMaple.batterytagreader",
  },
  {
    platform: "iPhone",
    store: "App Store",
    description: "Read and manage battery tags with the FRCBatteryReader iPhone app.",
    url: "https://apps.apple.com/ca/app/frcbatteryreader/id6752791758",
  },
];

const references = [
  { label: "Battery tracking solution", url: "https://github.com/sikaxn/FRC-Custom-CAN-Sensor/wiki/900.-IronMaple-RFID-Battery-Tracking-Solution" },
  { label: "BEST battery tag protocol", url: "https://github.com/sikaxn/FRC-Custom-CAN-Sensor/wiki/901.-BEST-%28Battery-Exchange-via-Standard-Tag%29-Protocol" },
  { label: "Battery Reader app", url: "https://github.com/sikaxn/FRC-Custom-CAN-Sensor/wiki/902.-IronMaple-RFID-FRC-Battery-Reader-App" },
  { label: "Legacy ESP32 API reference", url: "https://github.com/sikaxn/FRC-Custom-CAN-Sensor/wiki/903.-API-docs-for-RFID-Battery-Tracking-and-Addressable-LED" },
];

export default function HelpPage() {
  return <>
    <div className="page-heading"><div><div className="eyebrow">RESOURCES</div><h1>Help</h1><p>Mobile apps, the robot example, and battery tag documentation.</p></div></div>
    <section className="panel help-example"><div className="panel-title"><Download size={18}/><h2>WPILib robot example</h2></div><p className="panel-description">Download the Java project that connects to Battery Tracker through SystemCore&apos;s local NetworkTables server. The service owns all tag writes.</p><a className="primary-button" href="/downloads/battery-tracker-wpilib-example.zip" download><Download size={16}/> Download project ZIP</a></section>
    <section className="panel help-example"><div className="panel-title"><Radio size={18}/><h2>Use NetworkTables directly</h2></div><p className="panel-description">Read named battery and session topics or publish optional voltage, power, and energy measurements. JSON remains an option for the robot driver. Custom clients can disable version enforcement in Settings.</p><div className="help-actions"><Link className="secondary-button" href="/help/networktables/">Read the NT guide <ArrowUpRight size={16}/></Link><a className="secondary-button" href="/downloads/networktables.md" download><Download size={16}/> Download Markdown</a></div></section>
    <div className="section-heading help-heading"><div><h2>Phone apps</h2><p>Use your phone&apos;s NFC reader with battery tags.</p></div></div>
    <div className="app-download-grid">
      {apps.map(app => <section className="panel app-download-card" key={app.platform}>
        <div className="download-icon"><Smartphone size={24}/></div>
        <h2>{app.platform}</h2>
        <p>{app.description}</p>
        <a className="secondary-button" href={app.url} target="_blank" rel="noopener noreferrer">Open in {app.store} <ArrowUpRight size={16}/></a>
      </section>)}
    </div>
    <section className="panel help-resources"><div className="panel-title"><BookOpen size={18}/><h2>Reference pages</h2></div><p className="panel-description">These pages describe the original tag format and ESP32 system. Use the ZIP above for this SystemCore robot interface.</p><div className="help-link-list">{references.map(page => <a key={page.url} href={page.url} target="_blank" rel="noopener noreferrer">{page.label}<ArrowUpRight size={15}/></a>)}</div></section>
  </>;
}
