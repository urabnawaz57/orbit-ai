import LegalLayout from "@/components/LegalLayout";
import { PRIVACY } from "@/content/legal";
export const metadata = { title: "Privacy - FalcTrust", description: "Privacy of FalcTrust trade compliance." };
export default function Page() { return <LegalLayout doc={ PRIVACY } />; }
