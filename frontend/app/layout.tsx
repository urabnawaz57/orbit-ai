import type { Metadata } from "next";
import { Inter } from "next/font/google";
import "./globals.css";
import Shell from "@/components/Shell";
import { UserProvider } from "@/context/UserContext";

const inter = Inter({ subsets: ["latin"] });
export const metadata: Metadata = { title: "Orbit AI", description: "Compliance" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className={`${inter.className} bg-slate-50 text-slate-900 antialiased`}>
        <UserProvider><Shell>{children}</Shell></UserProvider>
      </body>
    </html>
  );
}
