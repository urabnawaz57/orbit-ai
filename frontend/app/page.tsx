import { redirect } from "next/navigation";

export default function Home() {
  // Automatically redirect to the dashboard when someone visits the main URL
  redirect("/dashboard");
}
