import type { Metadata } from "next";
import "./styles.css";

export const metadata: Metadata = {
  title: "MarketHub",
  description: "A private dashboard for your market watchlists and events.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en"><body>{children}</body></html>;
}
