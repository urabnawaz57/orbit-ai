import LegalLayout from "@/components/LegalLayout";
import { DISCLAIMER } from "@/content/legal";
export const metadata = { title: "Disclaimer - FalcTrust", description: "Disclaimer of FalcTrust trade compliance." };
export default function Page() { return <LegalLayout doc={ DISCLAIMER } />; }
