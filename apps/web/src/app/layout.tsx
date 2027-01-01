import type { Metadata } from "next";
import "./globals.css";
import { Providers } from "@/components/Providers";

export const metadata: Metadata = {
  metadataBase: new URL("https://gnapak.vichith.in"),
  title: "Gnapak: shared memory for AI agents",
  description: "Agents forget. Gnapak doesn't. What one agent learns, the next one knows, and you decide what stays.",
  openGraph: {
    title: "Agents forget. Gnapak doesn't.",
    description: "One shared memory for all your AI agents. You decide what stays.",
    url: "/",
    siteName: "Gnapak",
    images: [{ url: "/share.jpg", width: 1200, height: 630, alt: "Agents forget. Gnapak doesn't." }],
  },
  twitter: { card: "summary_large_image" },
};

const FONTS =
  "https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500&family=Inter:wght@400;500;600&family=Syne:wght@600;700;800&family=Ramabhadra&display=swap";

// Runs before the page is drawn, so people who are signed in never see the landing page flash by
const SIGNED_IN = `try{localStorage.getItem("gnapak_token")&&document.documentElement.classList.add("signed-in")}catch{}`;

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: SIGNED_IN }} />
        <link rel="preconnect" href="https://fonts.gstatic.com" crossOrigin="anonymous" />
        <link rel="stylesheet" href={FONTS} />
      </head>
      <body>
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
