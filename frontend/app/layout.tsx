import type { Metadata } from "next";
import localFont from "next/font/local";
import "./styles.css";
import { ThemeProvider } from "../components/theme";

const dmSans = localFont({
  src: "./fonts/dm-sans-latin.woff2",
  weight: "400 800",
  variable: "--font-dm-sans",
  display: "swap",
});

export const metadata: Metadata = {
  title: "Argus",
  description: "A private dashboard for your market watchlists and events.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en" className={dmSans.variable}><body><ThemeProvider>{children}</ThemeProvider></body></html>;
}
