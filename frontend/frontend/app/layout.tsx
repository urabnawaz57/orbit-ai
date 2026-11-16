import type { Metadata } from "next";
import { Inter } from "next/font/google";
import "./globals.css";
import Shell, { User } from "@/components/Shell";

const inter = Inter({ subsets: ["latin"] });

export const metadata: Metadata = {
  title: "Orbit AI | Enterprise Trade Compliance",
  description: "Automated UCP 600 Trade Compliance engine.",
};

const dummyUser: User = {
  name: "Umair",
  email: "admin@orbitai.com",
  role: "Admin",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body className={`${inter.className} bg-slate-50 text-slate-900 antialiased`}>
        <Shell user={dummyUser}>{children}</Shell>
      </body>
    </html>
  );
}
