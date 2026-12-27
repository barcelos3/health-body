import type { Metadata } from "next";

import { ProfilePage } from "@/components/account/profile-page";

export const metadata: Metadata = { title: "Perfil de saúde · Health Body" };

export default function Page() {
  return <ProfilePage />;
}
