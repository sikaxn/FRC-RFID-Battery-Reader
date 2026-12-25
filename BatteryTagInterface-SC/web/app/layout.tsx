import type { Metadata } from "next";
import type { ReactNode } from "react";
import { AppShell } from "@/components/AppShell";
import { TimeDisplayProvider } from "@/lib/time-display";
import "./globals.css";

export const metadata: Metadata = {
  title: "Battery Tracker",
  description: "SystemCore battery tag management and diagnostics",
  icons: { icon: "/app-icon.png" },
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>
        <TimeDisplayProvider><AppShell>{children}</AppShell></TimeDisplayProvider>
      </body>
    </html>
  );
}
