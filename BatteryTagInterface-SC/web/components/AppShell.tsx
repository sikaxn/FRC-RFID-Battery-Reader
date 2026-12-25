"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Activity, ArrowUpRight, BatteryFull, CircleHelp, Settings2, Wrench } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { getJson } from "@/lib/api";
import type { ServiceStatus } from "@/lib/types";

const navigation = [
  { href: "/", label: "Status", icon: Activity },
  { href: "/maintenance/", label: "Maintenance", icon: Wrench },
  { href: "/settings/", label: "Settings", icon: Settings2 },
];

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const [service, setService] = useState<ServiceStatus | null>(null);
  const [reachable, setReachable] = useState(false);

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
          <div className="brand-icon"><BatteryFull size={23} strokeWidth={2.1} /></div>
          <div><div className="brand-title">Battery Tag</div><div className="brand-subtitle">SYSTEMCORE INTERFACE</div></div>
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
          <div className="topbar-identity"><span className="topbar-mark">BT</span><span>Battery Tag Interface</span></div>
          <div className="topbar-right"><span className={`topbar-indicator ${reachable ? "online" : "offline"}`}>{reachable ? "Live" : "Offline"}</span><a href="http://172.26.0.1/system" target="_blank" rel="noreferrer" title="Open SystemCore console"><CircleHelp size={18}/></a></div>
        </header>
        <main className="content">{children}</main>
        <footer className="page-footer">Battery Tag Interface <span>·</span> SystemCore</footer>
      </div>
    </div>
  );
}
