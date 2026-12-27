import { AccountShell } from "@/components/account/account-shell";

export default function ContaLayout({ children }: LayoutProps<"/">) {
  return <AccountShell>{children}</AccountShell>;
}
