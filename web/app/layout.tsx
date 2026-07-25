import type { Metadata } from "next";
import "./styles.css";

export const metadata: Metadata = {
  title: "EcoLoop AI | Building Agent",
  description: "Grid-aware, explainable building operations",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en"><body>{children}</body></html>;
}
