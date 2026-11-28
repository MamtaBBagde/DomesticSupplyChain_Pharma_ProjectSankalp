import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Project Sankalp | Supply Chain Control",
  description:
    "Executive control tower for claims triage and audit, CFA allocation, FEFO risk, and pre-scheme guardrails.",
};

export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
