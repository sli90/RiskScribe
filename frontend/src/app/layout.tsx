import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "RiskScribe · CIROH",
  description:
    "Turn a requirement into a verified, source-backed SVG infographic.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className="h-full antialiased">
      <body className="min-h-full flex flex-col">{children}</body>
    </html>
  );
}
