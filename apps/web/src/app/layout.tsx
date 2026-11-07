import type { Metadata } from "next";

import "./globals.css";

export const metadata: Metadata = {
  title: "archiMap",
  description: "Site analysis diagrams and CAD site models for studio projects",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
