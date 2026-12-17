import type { ReactNode } from "react";

import { AuthLayoutChrome } from "./auth-layout-chrome";

export default function AuthLayout({ children }: { children: ReactNode }) {
  return <AuthLayoutChrome>{children}</AuthLayoutChrome>;
}
