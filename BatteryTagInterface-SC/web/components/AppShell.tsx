"use client";

import Link from "next/link";
import Image from "next/image";
import { usePathname } from "next/navigation";
import { Activity, ArrowUpRight, CircleHelp, Settings2, Tag, Wrench } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { getJson } from "@/lib/api";
import { useTimeDisplay } from "@/lib/time-display";
import type { ServiceStatus } from "@/lib/types";

const navigation = [
  { href: "/", label: "Status", icon: Activity },
  { href: "/battery-tag/", label: "Battery Tag", icon: Tag },
  { href: "/maintenance/", label: "Tag Maintenance", icon: Wrench },
  { href: "/settings/", label: "Settings", icon: Settings2 },
  { href: "/help/", label: "Help", icon: CircleHelp },
];

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const [service, setService] = useState<ServiceStatus | null>(null);
  const [reachable, setReachable] = useState(false);
  const { mode, setMode } = useTimeDisplay();

  useEffect(() => {
    let active = true;
    const refresh = async () => {
      try {
        const result = await getJson<ServiceStatus>("/api/service/status");
        if (active) { setService(result); setReachable(true); }
      } catch {
        if (active) setReachable(false);
      }
    };
    void refresh();
    const timer = window.setInterval(refresh, 5000);
    return () => { active = false; window.clearInterval(timer); };
  }, []);

  return (
    <div className="app-layout">
      <aside className="sidebar">
        <div className="brand-row">
          <div className="brand-icon"><Image src="/app-icon.png" width={41} height={41} alt="" unoptimized /></div>
          <div><div className="brand-title">Battery Tracker</div><div className="brand-subtitle">SYSTEMCORE</div></div>
        </div>
        <div className="sidebar-section-label">WORKSPACE</div>
        <nav className="nav-list" aria-label="Primary navigation">
          {navigation.map(({ href, label, icon: Icon }) => {
            const selected = pathname.replace(/\/$/, "") === href.replace(/\/$/, "");
            return <Link key={href} href={href} className={`nav-link ${selected ? "selected" : ""}`} aria-current={selected ? "page" : undefined}>
              <Icon size={18} strokeWidth={1.9} /><span>{label}</span>
            </Link>;
          })}
        </nav>
        <div className="sidebar-spacer" />
        <div className="sidebar-service">
          <span className={`pulse-dot ${reachable ? "online" : "offline"}`} />
          <div><strong>{reachable ? "Service running" : "Service unavailable"}</strong><span>{service ? `Package v${service.version}` : "Checking connection"}</span></div>
        </div>
        <a className="sidebar-system-link" href="http://172.26.0.1/system" target="_blank" rel="noreferrer">
          SystemCore console <ArrowUpRight size={15} />
        </a>
      </aside>
      <div className="main-column">
        <header className="topbar">
          <div className="topbar-identity"><Image className="topbar-app-icon" src="/app-icon.png" width={28} height={28} alt="" unoptimized /><span>Battery Tracker</span></div>
          <div className="topbar-right"><div className="time-mode-toggle" role="group" aria-label="Displayed time zone"><button type="button" aria-pressed={mode === "utc"} onClick={() => setMode("utc")}>UTC</button><button type="button" aria-pressed={mode === "local"} onClick={() => setMode("local")}>Local</button></div><span className={`topbar-indicator ${reachable ? "online" : "offline"}`}>{reachable ? "Live" : "Offline"}</span><a href="http://172.26.0.1/system" target="_blank" rel="noreferrer" title="Open SystemCore console"><CircleHelp size={18}/></a></div>
        </header>
        <main className={`content ${pathname === "/" ? "status-content" : ""}`}>{children}</main>
        <footer className="page-footer">Battery Tracker <span>·</span> SystemCore</footer>
      </div>
    </div>
  );
}
