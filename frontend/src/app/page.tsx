import Link from "next/link";
import { ArrowRight } from "lucide-react";

import { BrandWordmark } from "@/components/brand-wordmark";
import { ThemeToggle } from "@/components/theme-toggle";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

export default function HomePage() {
  return (
    <div className="min-h-screen bg-bg">
      <header className="border-b border-border bg-surface">
        <div className="mx-auto flex h-[68px] max-w-[1120px] items-center justify-between px-4 sm:px-6">
          <BrandWordmark />
          <div className="flex items-center gap-3">
            <ThemeToggle />
            <Button asChild size="sm">
              <Link href="/styleguide">
                View Styleguide
                <ArrowRight className="h-4 w-4" strokeWidth={1.75} />
              </Link>
            </Button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-[1120px] px-4 py-16 sm:px-6">
        <Card className="max-w-2xl">
          <CardHeader>
            <div className="mb-2">
              <Badge variant="accent">M0 Foundations Active</Badge>
            </div>
            <CardTitle className="text-[30px] leading-[1.2] tracking-[-0.02em]">
              GetSwydd Workspace Ready
            </CardTitle>
            <CardDescription className="text-[16px]">
              The full marketing landing page, authentication flows, and student dashboard begin in M1.
              Explore the design tokens and component primitives on the styleguide route.
            </CardDescription>
          </CardHeader>
          <CardContent className="flex flex-wrap gap-3">
            <Button asChild>
              <Link href="/styleguide">
                Open /styleguide
                <ArrowRight className="h-4 w-4" strokeWidth={1.75} />
              </Link>
            </Button>
          </CardContent>
        </Card>
      </main>
    </div>
  );
}
