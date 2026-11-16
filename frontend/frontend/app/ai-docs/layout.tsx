import Shell, { User } from "@/components/Shell";

export default function SubLayout({ children }: { children: React.ReactNode }) {
  const dummyUser: User = { name: "Umair", email: "admin@orbitai.com", role: "Admin" };
  return <Shell user={dummyUser}>{children}</Shell>;
}
