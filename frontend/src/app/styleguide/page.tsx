import { notFound } from "next/navigation";

import { StyleguideClient } from "./styleguide-client";

export const dynamic = "force-dynamic";

export default function StyleguidePage() {
  const isProd = process.env.NODE_ENV === "production";
  const allowStyleguide = process.env.ENABLE_STYLEGUIDE === "true";

  if (isProd && !allowStyleguide) {
    notFound();
  }

  return <StyleguideClient />;
}
