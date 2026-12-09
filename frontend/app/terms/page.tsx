import LegalLayout from "@/components/LegalLayout";
import { TERMS } from "@/content/legal";
export const metadata = { title: "Terms - FalcTrust", description: "Terms of FalcTrust trade compliance." };
export default function Page() { return <LegalLayout doc={ TERMS } />; }
