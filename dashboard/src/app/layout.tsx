import type { Metadata, Viewport } from "next";
import { Anek_Bangla, Anek_Devanagari, Anek_Kannada, Anek_Latin } from "next/font/google";
import "./globals.css";

// One family with a script for every language a rider reads: Latin, Devanagari, Bengali, Kannada.
// The width axis gives the condensed, meter-like figures.
const latin = Anek_Latin({ variable: "--font-latin", subsets: ["latin"], axes: ["wdth"] });
const devanagari = Anek_Devanagari({ variable: "--font-devanagari", subsets: ["devanagari"], axes: ["wdth"] });
const bangla = Anek_Bangla({ variable: "--font-bangla", subsets: ["bengali"], axes: ["wdth"] });
const kannada = Anek_Kannada({ variable: "--font-kannada", subsets: ["kannada"], axes: ["wdth"] });

export const metadata: Metadata = {
  title: "PayCheck",
  description: "Checks whether delivery apps paid riders what their own rules say, and pools the evidence.",
};

export const viewport: Viewport = { themeColor: "#1E5A3A" };

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={`${latin.variable} ${devanagari.variable} ${bangla.variable} ${kannada.variable}`}>
      <body>{children}</body>
    </html>
  );
}
