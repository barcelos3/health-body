import { AuthShell } from "@/components/auth/auth-shell";

export default function EntradaLayout({ children }: LayoutProps<"/">) {
  return <AuthShell>{children}</AuthShell>;
}
