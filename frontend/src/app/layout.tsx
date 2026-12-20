import type { Metadata } from "next";
import { Archivo, Geist, Geist_Mono } from "next/font/google";
import localFont from "next/font/local";
import { NextIntlClientProvider } from "next-intl";
import { getLocale, getMessages, getTranslations } from "next-intl/server";
import type { ReactNode } from "react";

import { Providers } from "@/components/providers";

import "./globals.css";

const display = Archivo({
  subsets: ["latin"],
  axes: ["wdth"],
  variable: "--font-display",
  display: "swap",
});

const geistSans = Geist({
  variable: "--font-geist-sans",
  subsets: ["latin"],
});

const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
});

const notoTelugu = localFont({
  src: [
    { path: "../fonts/noto-sans-telugu-telugu-400-normal.woff2", weight: "400", style: "normal" },
    { path: "../fonts/noto-sans-telugu-telugu-500-normal.woff2", weight: "500", style: "normal" },
    { path: "../fonts/noto-sans-telugu-telugu-600-normal.woff2", weight: "600", style: "normal" },
    { path: "../fonts/noto-sans-telugu-telugu-700-normal.woff2", weight: "700", style: "normal" },
  ],
  variable: "--font-noto-telugu",
  display: "swap",
});

const notoDevanagari = localFont({
  src: [
    {
      path: "../fonts/noto-sans-devanagari-devanagari-400-normal.woff2",
      weight: "400",
      style: "normal",
    },
    {
      path: "../fonts/noto-sans-devanagari-devanagari-500-normal.woff2",
      weight: "500",
      style: "normal",
    },
    {
      path: "../fonts/noto-sans-devanagari-devanagari-600-normal.woff2",
      weight: "600",
      style: "normal",
    },
    {
      path: "../fonts/noto-sans-devanagari-devanagari-700-normal.woff2",
      weight: "700",
      style: "normal",
    },
  ],
  variable: "--font-noto-devanagari",
  display: "swap",
});

export const metadata: Metadata = {
  title: "GetSwydd",
  description:
    "Upload your resume once. GetSwydd reads it, finds opportunities that fit, and tells you before deadlines slip.",
};

export default async function RootLayout({ children }: { children: ReactNode }) {
  const locale = await getLocale();
  const messages = await getMessages();
  const t = await getTranslations("common");

  return (
    <html
      lang={locale}
      className={`${geistSans.variable} ${geistMono.variable} ${display.variable} ${notoTelugu.variable} ${notoDevanagari.variable}`}
      suppressHydrationWarning
    >
      <body className="min-h-screen bg-bg text-text antialiased">
        <NextIntlClientProvider locale={locale} messages={messages} timeZone="Asia/Kolkata">
          <Providers>
            <a
              href="#main-content"
              className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-[100] focus:inline-flex focus:min-h-[44px] focus:items-center focus:rounded-full focus:bg-[#183F60] focus:px-4 focus:py-2 focus:text-[14px] focus:font-semibold focus:text-white focus:shadow-lg focus:outline-none focus:ring-2 focus:ring-[#65bed0]"
            >
              {t("skipToMain")}
            </a>
            {children}
          </Providers>
        </NextIntlClientProvider>
      </body>
    </html>
  );
}
